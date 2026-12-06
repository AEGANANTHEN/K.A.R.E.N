"""Explicit, bounded WAV audio recording and validation for KAREN."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import TYPE_CHECKING, Any
import wave

from karen.config import AudioConfig
from karen.voice.microphone import (
    AudioDeviceInfo,
    MicrophoneError,
    _get_backend,
    validate_input_device,
)

if TYPE_CHECKING:
    from karen.config import KarenConfig


class AudioRecordingError(RuntimeError):
    """Raised when microphone recording fails or lacks explicit user consent."""


class AudioValidationError(ValueError):
    """Raised when a recorded WAV file is missing, empty, or malformed."""


@dataclass(frozen=True, slots=True)
class RecordingResult:
    """Metadata and validation summary for a completed WAV recording."""

    file_path: Path
    device: AudioDeviceInfo
    sample_rate: int
    channels: int
    sample_width_bytes: int
    duration_seconds: float
    frame_count: int
    file_size_bytes: int
    created_at: str


def validate_wav_file(
    wav_path: Path | str,
    *,
    expected_sample_rate: int | None = None,
    expected_channels: int | None = None,
    min_frames: int = 1,
) -> dict[str, int | float]:
    """Validate WAV header integrity, format, and non-empty audio frames."""
    path = Path(wav_path)
    if not path.is_file():
        raise AudioValidationError(f"WAV file does not exist: {path}")
    file_size = path.stat().st_size
    if file_size <= 44:
        raise AudioValidationError(f"WAV file is empty or truncated ({file_size} bytes): {path}")

    try:
        with wave.open(str(path), "rb") as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
    except (wave.Error, EOFError, OSError) as exc:
        raise AudioValidationError(f"Invalid WAV file {path}: {exc}") from exc

    if expected_channels is not None and nchannels != expected_channels:
        raise AudioValidationError(
            f"Expected {expected_channels} channel(s), found {nchannels} in {path}"
        )
    if expected_sample_rate is not None and framerate != expected_sample_rate:
        raise AudioValidationError(
            f"Expected sample rate {expected_sample_rate}Hz, found {framerate}Hz in {path}"
        )
    if sampwidth != 2:
        raise AudioValidationError(f"Expected 16-bit PCM (sampwidth=2), found {sampwidth} in {path}")
    if nframes < min_frames:
        raise AudioValidationError(
            f"WAV file contains insufficient audio frames ({nframes} < {min_frames}): {path}"
        )

    duration = nframes / float(framerate)
    return {
        "channels": nchannels,
        "sample_width_bytes": sampwidth,
        "sample_rate": framerate,
        "frame_count": nframes,
        "duration_seconds": duration,
        "file_size_bytes": file_size,
    }


def cleanup_recording(wav_path: Path | str) -> bool:
    """Delete a temporary recording file if it exists. Returns True if removed."""
    path = Path(wav_path)
    if path.is_file():
        path.unlink()
        return True
    return False


class AudioRecorder:
    """Explicitly initiated, bounded-duration WAV microphone recorder."""

    def __init__(
        self,
        config: AudioConfig | None = None,
        *,
        backend: Any | None = None,
        base_dir: Path | None = None,
    ) -> None:
        self._config = config or AudioConfig()
        self._backend = backend
        self._base_dir = base_dir
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._timer: threading.Timer | None = None
        self._stream: Any | None = None
        self._chunks: list[bytes] = []
        self._status = "idle"
        self._active_device: AudioDeviceInfo | None = None
        self._active_output_path: Path | None = None
        self._last_error: str | None = None
        self._endpoint: Any | None = None

    @classmethod
    def from_config(
        cls,
        config: KarenConfig,
        *,
        backend: Any | None = None,
        base_dir: Path | None = None,
    ) -> AudioRecorder:
        """Create an AudioRecorder bound to KarenConfig.audio."""
        return cls(config.audio, backend=backend, base_dir=base_dir)

    @property
    def config(self) -> AudioConfig:
        return self._config

    @property
    def status(self) -> str:
        return self._status

    @property
    def is_recording(self) -> bool:
        return self._status == "recording"

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def _resolve_output_path(self, output_path: Path | str | None) -> Path:
        if output_path is not None:
            candidate = Path(output_path)
        else:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            candidate = self._config.output_dir / f"recording_{stamp}.wav"
        if not candidate.is_absolute() and self._base_dir is not None:
            candidate = self._base_dir / candidate
        return candidate

    def start_recording(
        self,
        *,
        duration_seconds: float | None = None,
        output_path: Path | str | None = None,
        explicit_user_consent: bool = False,
        endpoint: Any | None = None,
    ) -> Path:
        """Start capturing microphone audio after verifying consent and device health.

        ``endpoint`` (Day 9) is an optional object with ``feed(pcm: bytes) -> bool``;
        when it returns True capture stops early (end of speech detected).
        """
        if not explicit_user_consent:
            raise AudioRecordingError(
                "Explicit user consent is required before activating the microphone."
            )
        if self.is_recording:
            raise AudioRecordingError("Recording is already in progress.")

        duration = (
            self._config.default_duration_seconds
            if duration_seconds is None
            else float(duration_seconds)
        )
        if duration <= 0 or duration > self._config.max_duration_seconds:
            raise ValueError(
                f"duration_seconds must be > 0 and <= {self._config.max_duration_seconds}, "
                f"got {duration!r}"
            )

        sd = _get_backend(self._backend)
        try:
            device = validate_input_device(
                self._config.input_device,
                sample_rate=self._config.sample_rate,
                channels=self._config.channels,
                backend=sd,
            )
        except MicrophoneError as exc:
            self._status = "error"
            self._last_error = str(exc)
            raise AudioRecordingError(str(exc)) from exc

        target_path = self._resolve_output_path(output_path)
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._status = "error"
            self._last_error = str(exc)
            raise AudioRecordingError(
                f"Failed to prepare recording directory {target_path.parent}: {exc}"
            ) from exc

        self._chunks = []
        self._last_error = None
        self._stop_event.clear()
        self._active_device = device
        self._active_output_path = target_path
        self._endpoint = endpoint

        def _callback(indata: Any, frames: int, time_info: Any, status: Any) -> None:
            if status:
                self._last_error = str(status)
            with self._lock:
                if self._stop_event.is_set():
                    return
                chunk = bytes(indata)
                self._chunks.append(chunk)
                detector = self._endpoint
            if detector is not None:
                try:
                    ended = detector.feed(chunk)
                except Exception as exc:  # noqa: BLE001 - never crash the audio thread
                    self._last_error = f"end-of-speech detector failed: {exc}"
                    ended = True
                if ended:
                    # Do not stop the PortAudio stream from inside its own callback;
                    # the waiting thread calls stop_recording().
                    self._stop_event.set()

        try:
            stream = sd.RawInputStream(
                samplerate=self._config.sample_rate,
                channels=self._config.channels,
                dtype="int16",
                device=device.id,
                callback=_callback,
            )
            stream.start()
        except PermissionError as exc:
            self._status = "error"
            self._last_error = str(exc)
            raise AudioRecordingError(
                "Microphone access was denied by Windows privacy permissions."
            ) from exc
        except Exception as exc:
            self._status = "error"
            self._last_error = str(exc)
            raise AudioRecordingError(
                f"Failed to start recording on '{device.name}' (id={device.id}): {exc}"
            ) from exc

        self._stream = stream
        self._status = "recording"
        self._timer = threading.Timer(duration, self._on_duration_elapsed)
        self._timer.daemon = True
        self._timer.start()
        return target_path

    def _on_duration_elapsed(self) -> None:
        """Stop capturing immediately when the bounded duration timer fires."""
        self._stop_event.set()
        stream = self._stream
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass

    def stop_recording(self) -> RecordingResult:
        """Stop an active recording, write WAV output, and validate the file."""
        if not self.is_recording or self._stream is None or self._active_output_path is None:
            raise AudioRecordingError("No active recording to stop.")

        self._stop_event.set()
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

        stream = self._stream
        self._stream = None
        try:
            stream.stop()
        except Exception as exc:
            self._status = "error"
            self._last_error = str(exc)
            raise AudioRecordingError(f"Failed while stopping audio stream: {exc}") from exc
        finally:
            try:
                stream.close()
            except Exception:
                pass

        with self._lock:
            pcm_bytes = b"".join(self._chunks)
            self._chunks = []

        if not pcm_bytes:
            self._status = "error"
            self._last_error = "No audio frames were captured from the microphone."
            raise AudioRecordingError(self._last_error)

        output_path = self._active_output_path
        device = self._active_device
        assert device is not None

        try:
            with wave.open(str(output_path), "wb") as wf:
                wf.setnchannels(self._config.channels)
                wf.setsampwidth(self._config.sample_width_bytes)
                wf.setframerate(self._config.sample_rate)
                wf.writeframes(pcm_bytes)
        except OSError as exc:
            self._status = "error"
            self._last_error = str(exc)
            raise AudioRecordingError(f"Failed to write WAV file {output_path}: {exc}") from exc

        try:
            stats = validate_wav_file(
                output_path,
                expected_sample_rate=self._config.sample_rate,
                expected_channels=self._config.channels,
                min_frames=1,
            )
        except AudioValidationError as exc:
            self._status = "error"
            self._last_error = str(exc)
            raise
        self._status = "completed"
        return RecordingResult(
            file_path=output_path,
            device=device,
            sample_rate=int(stats["sample_rate"]),
            channels=int(stats["channels"]),
            sample_width_bytes=int(stats["sample_width_bytes"]),
            duration_seconds=float(stats["duration_seconds"]),
            frame_count=int(stats["frame_count"]),
            file_size_bytes=int(stats["file_size_bytes"]),
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def record(
        self,
        *,
        duration_seconds: float | None = None,
        output_path: Path | str | None = None,
        explicit_user_consent: bool = False,
    ) -> RecordingResult:
        """Record for a bounded duration with explicit user consent and validate WAV."""
        self.start_recording(
            duration_seconds=duration_seconds,
            output_path=output_path,
            explicit_user_consent=explicit_user_consent,
        )
        duration = (
            self._config.default_duration_seconds
            if duration_seconds is None
            else float(duration_seconds)
        )
        self._stop_event.wait(timeout=duration + 1.0)
        return self.stop_recording()

    def record_until_silence(
        self,
        *,
        max_duration_seconds: float | None = None,
        output_path: Path | str | None = None,
        explicit_user_consent: bool = False,
        vad_settings: Any | None = None,
    ) -> tuple[RecordingResult, Any]:
        """Day 9: record until the speaker stops (or ``max_duration_seconds``).

        Returns ``(RecordingResult, EndpointDetector)``; inspect
        ``detector.end_reason`` ("silence", "no_speech" or None = hit the cap).
        """
        from karen.voice.vad import EndpointDetector

        cap = self._config.max_duration_seconds if max_duration_seconds is None else float(max_duration_seconds)
        detector = EndpointDetector(self._config.sample_rate, vad_settings)
        self.start_recording(
            duration_seconds=cap,
            output_path=output_path,
            explicit_user_consent=explicit_user_consent,
            endpoint=detector,
        )
        self._stop_event.wait(timeout=cap + 1.0)
        try:
            return self.stop_recording(), detector
        finally:
            self._endpoint = None
