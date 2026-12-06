"""Text-to-speech for KAREN (Day 8).

``WindowsTTS`` uses the built-in Windows System.Speech synthesizer (offline,
no downloads). The default female voice is chosen from ``preferred_voice``
(e.g. "Microsoft Zira Desktop"); an exact voice can be set with KAREN_TTS_VOICE.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from karen.config import KarenConfig
from karen.voice._powershell import PowerShellRunner, SpeechError, run_powershell


@dataclass(frozen=True, slots=True)
class VoiceInfo:
    name: str
    gender: str
    culture: str


_CODE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
_URL_RE = re.compile(r"https?://\S+")
_MARKDOWN_RE = re.compile(r"[*_#`>|~]+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def prepare_speech_text(text: str, max_chars: int) -> str:
    """Turn a (markdown-ish, untrusted) reply into clean text for speaking."""
    if not isinstance(text, str):
        return ""
    cleaned = _CODE_BLOCK_RE.sub(" (code omitted) ", text)
    cleaned = _URL_RE.sub(" link ", cleaned)
    cleaned = _MARKDOWN_RE.sub(" ", cleaned)
    cleaned = _CONTROL_RE.sub(" ", cleaned)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_chars:
        cut = cleaned[:max_chars]
        boundary = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        cleaned = (cut[: boundary + 1] if boundary > max_chars // 2 else cut).rstrip()
    return cleaned


class TTSEngine(ABC):
    """Abstract text-to-speech engine."""

    name = "base"

    @abstractmethod
    def list_voices(self) -> list[VoiceInfo]:
        """Return installed, enabled voices."""

    @abstractmethod
    def speak(self, text: str) -> None:
        """Speak ``text`` on the default audio device (blocking)."""

    @abstractmethod
    def synthesize_to_wav(self, text: str, path: Path | str) -> Path:
        """Write ``text`` as 16 kHz mono 16-bit PCM WAV to ``path``."""

    @property
    def voice_name(self) -> str:  # pragma: no cover - overridden
        return ""

    def open_stream(self, max_chars: int = 1500):
        """Day 9: a StreamingSpeaker that speaks sentence by sentence.

        Default: call ``speak()`` once per sentence. Engines may override with
        a lower-latency backend.
        """
        from karen.voice.speaker import CallableSpeechBackend, StreamingSpeaker

        return StreamingSpeaker(CallableSpeechBackend(self.speak), max_chars=max_chars)


_VOICES_SCRIPT = r"""
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  try {
    Send-Result @($s.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object {
      @{ name = $_.VoiceInfo.Name; gender = "$($_.VoiceInfo.Gender)"; culture = "$($_.VoiceInfo.Culture)" } })
  } finally { $s.Dispose() }
"""

_SPEAK_SCRIPT = r"""
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  try {
    $s.SelectVoice([string]$req.voice)
    $s.Rate = [int]$req.rate
    $s.Volume = [int]$req.volume
    if ($req.path) {
      $fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,
        [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
      $s.SetOutputToWaveFile([string]$req.path, $fmt)
    } else {
      $s.SetOutputToDefaultAudioDevice()
    }
    $s.Speak([string]$req.text)
  } finally { $s.Dispose() }
  Send-Result @{ ok = $true }
"""

_GENDER_FOR_PREFERENCE = {"female": "Female", "male": "Male"}


class WindowsTTS(TTSEngine):
    """Built-in Windows (System.Speech / SAPI) synthesizer."""

    name = "windows-sapi"

    def __init__(self, config: KarenConfig, *, runner: PowerShellRunner | None = None) -> None:
        self._config = config
        self._speech = config.speech
        self._runner = runner or run_powershell
        self._voice: VoiceInfo | None = None

    def list_voices(self) -> list[VoiceInfo]:
        data = self._runner(_VOICES_SCRIPT, {}, float(self._speech.timeout_seconds))
        if isinstance(data, dict):  # a single voice is serialized as an object
            data = [data]
        if not isinstance(data, list):
            raise SpeechError("Unexpected voice list from the speech helper")
        return [VoiceInfo(str(v.get("name", "")), str(v.get("gender", "")), str(v.get("culture", "")))
                for v in data if isinstance(v, dict) and v.get("name")]

    def select_voice(self) -> VoiceInfo:
        """Pick the configured voice, else one matching preferred_voice; cached."""
        if self._voice is not None:
            return self._voice
        voices = self.list_voices()
        if not voices:
            raise SpeechError("No text-to-speech voices are installed")
        wanted = self._speech.tts_voice
        if wanted:
            match = next((v for v in voices if v.name.lower() == wanted.lower()), None)
            if match is None:
                names = ", ".join(v.name for v in voices)
                raise SpeechError(f"Voice {wanted!r} is not installed (available: {names})")
            self._voice = match
            return match
        gender = _GENDER_FOR_PREFERENCE.get(self._config.preferred_voice)
        candidates = [v for v in voices if gender is None or v.gender == gender] or voices
        english = [v for v in candidates if v.culture.lower().startswith("en")]
        self._voice = (english or candidates)[0]
        return self._voice

    @property
    def voice_name(self) -> str:
        return self.select_voice().name

    def _run(self, text: str, path: Path | None) -> None:
        spoken = prepare_speech_text(text, self._speech.tts_max_chars)
        if not spoken:
            raise SpeechError("Nothing to speak")
        payload = {
            "voice": self.select_voice().name,
            "rate": self._speech.tts_rate,
            "volume": self._speech.tts_volume,
            "text": spoken,
            "path": str(path) if path is not None else "",
        }
        # Allow roughly 1 s per 12 characters on top of the base timeout.
        timeout = float(self._speech.timeout_seconds) + len(spoken) / 12.0
        self._runner(_SPEAK_SCRIPT, payload, timeout)

    def speak(self, text: str) -> None:
        self._run(text, None)

    def open_stream(self, max_chars: int | None = None, *, launcher=None):
        """One persistent synthesizer process per reply (no per-sentence start-up)."""
        from karen.voice.speaker import PowerShellSpeechServer, StreamingSpeaker

        kwargs = {"launcher": launcher} if launcher is not None else {}
        server = PowerShellSpeechServer(self.select_voice().name, self._speech.tts_rate,
                                        self._speech.tts_volume, float(self._speech.timeout_seconds), **kwargs)
        return StreamingSpeaker(server, max_chars=max_chars or self._speech.tts_max_chars)

    def synthesize_to_wav(self, text: str, path: Path | str) -> Path:
        target = Path(path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        self._run(text, target)
        if not target.is_file():
            raise SpeechError("The speech helper did not create the WAV file")
        return target
