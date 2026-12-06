"""Whisper speech-to-text for KAREN (faster-whisper, CPU, fully offline).

The model is loaded ONLY from a local directory (``KAREN_WHISPER_MODEL_DIR``,
default ``models/whisper/base.en``) with ``local_files_only=True``; KAREN never
downloads models at runtime. Install the optional dependency with
``pip install faster-whisper`` and fetch a model once (see README).
"""

from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Any, Callable

from karen.config import KarenConfig
from karen.voice._powershell import SpeechError, SpeechUnavailableError
from karen.voice.recorder import AudioValidationError, validate_wav_file
from karen.voice.stt import NoSpeechDetectedError, STTEngine, Transcription

ModelFactory = Callable[[str], Any]

# Preferred models, most accurate first (all English-only, CPU friendly). A configured
# folder that is missing falls back to the next one that is installed.
MODEL_PREFERENCE = ("small.en", "base.en")
# Only the assistant's name: longer hint lists made Whisper drop a spoken first word that
# also appeared in the list (measured: "Search the web..." -> "the web...").
DEFAULT_HOTWORDS = "KAREN"
TARGET_PEAK = 0.7
MAX_GAIN = 8.0


def whisper_model_present(model_dir: Path | str) -> bool:
    """True when a CTranslate2 Whisper model directory looks complete."""
    d = Path(model_dir)
    return (d / "model.bin").is_file() and (d / "config.json").is_file()


def whisper_package_available() -> bool:
    """True if faster-whisper is installed (checked without importing the heavy package)."""
    import importlib.util
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


class WhisperSTT(STTEngine):
    """Offline Whisper transcription via faster-whisper (CPU, int8 by default)."""

    name = "whisper"

    def __init__(self, config: KarenConfig, *, model_factory: ModelFactory | None = None) -> None:
        self._speech = config.speech
        self._model_dir = self._resolve_dir(Path(self._speech.whisper_model_dir))
        self._language = self._speech.stt_culture.split("-")[0].lower() or "en"
        self._factory = model_factory
        self._model: Any = None
        self._lock = threading.Lock()

    @staticmethod
    def _resolve_dir(path: Path) -> Path:
        """Find an installed model: the configured folder, then other preferred sizes next to it.

        Relative paths are tried against the working folder and, in the packaged
        app, next to KAREN.exe.
        """
        import sys
        candidates = [path] + [path.parent / name for name in MODEL_PREFERENCE if name != path.name]
        for cand in candidates:
            options = [cand]
            if not cand.is_absolute() and getattr(sys, "frozen", False):
                options.append(Path(sys.executable).resolve().parent / cand)
            for option in options:
                if whisper_model_present(option):
                    return option
        return path

    @property
    def model_dir(self) -> Path:
        return self._model_dir

    @property
    def model_name(self) -> str:
        return self._model_dir.name

    def preload(self) -> None:
        """Load the model now (call from the GUI main thread at startup).

        Importing the native Whisper stack for the first time on a worker thread
        closed the packaged (PyInstaller) app on this machine; loading it once on
        the main thread avoids that and makes the first voice turn faster.
        """
        self._load()

    @staticmethod
    def _audio(path: Path):
        """Return float32 mono samples, loudness-normalised for quiet microphones (or the path)."""
        try:
            import wave

            import numpy as np
        except ImportError:
            return str(path)
        with wave.open(str(path), "rb") as wf:
            if wf.getsampwidth() != 2 or wf.getframerate() != 16000:
                return str(path)  # let faster-whisper resample other formats
            channels = wf.getnchannels()
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
        audio = pcm.astype(np.float32) / 32768.0
        if channels > 1:
            audio = audio.reshape(-1, channels).mean(axis=1)
        peak = float(np.abs(audio).max()) if audio.size else 0.0
        if 0.0 < peak < TARGET_PEAK:
            audio = audio * min(MAX_GAIN, TARGET_PEAK / peak)
        return audio

    def is_available(self) -> bool:
        return whisper_model_present(self._model_dir) and (
            self._factory is not None or whisper_package_available()
        )

    def _load(self) -> Any:
        with self._lock:
            if self._model is not None:
                return self._model
            if not whisper_model_present(self._model_dir):
                raise SpeechUnavailableError(
                    f"Whisper model not found in {self._model_dir} (expected model.bin and config.json)"
                )
            if self._factory is not None:
                self._model = self._factory(str(self._model_dir))
                return self._model
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise SpeechUnavailableError("faster-whisper is not installed in this environment") from exc
            try:
                self._model = WhisperModel(
                    str(self._model_dir.resolve()),
                    device="cpu",
                    compute_type=self._speech.whisper_compute_type,
                    local_files_only=True,
                )
            except Exception as exc:  # noqa: BLE001 - ctranslate2 raises RuntimeError/ValueError
                raise SpeechError(f"Could not load the Whisper model: {exc}") from exc
            return self._model

    def transcribe(self, wav_path: Path | str) -> Transcription:
        path = Path(wav_path).resolve()
        try:
            validate_wav_file(path)
        except AudioValidationError as exc:
            raise SpeechError(f"Cannot transcribe: {exc}") from exc
        model = self._load()
        try:
            segments, _info = model.transcribe(
                self._audio(path),
                language=self._language,
                beam_size=self._speech.whisper_beam_size,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 300},
                condition_on_previous_text=False,
                hotwords=self._speech.whisper_hotwords or None,
                temperature=[0.0, 0.2, 0.4],
            )
            parts = [(s.text.strip(), float(s.avg_logprob), float(getattr(s, "no_speech_prob", 0.0)))
                     for s in segments]
        except Exception as exc:  # noqa: BLE001
            raise SpeechError(f"Whisper transcription failed: {exc}") from exc
        kept = [(t, lp) for t, lp, nsp in parts if t and nsp < 0.8]
        text = " ".join(" ".join(t for t, _ in kept).split())
        if not text:
            raise NoSpeechDetectedError("No speech was recognized in the recording")
        confidence = sum(math.exp(min(0.0, lp)) for _, lp in kept) / len(kept)
        return Transcription(text=text, confidence=round(confidence, 3), segments=len(kept), engine=self.name)


def create_stt_engine(config: KarenConfig, **kwargs: Any) -> STTEngine:
    """Return the configured STT engine.

    ``KAREN_STT_ENGINE``: ``auto`` (Whisper when its model + package are present,
    otherwise Windows), ``whisper`` or ``windows``.
    """
    from karen.voice.stt import WindowsSTT

    choice = config.speech.stt_engine
    if choice == "windows":
        return WindowsSTT(config, **kwargs)
    whisper = WhisperSTT(config)
    if choice == "whisper" or whisper.is_available():
        return whisper
    return WindowsSTT(config, **kwargs)
