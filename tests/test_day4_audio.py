"""Day 4 automated unit tests for audio configuration, microphone detection, and WAV recording."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
import wave

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karen.config import AudioConfig, load_config  # noqa: E402
from karen.voice import (  # noqa: E402
    AudioRecorder,
    AudioRecordingError,
    AudioValidationError,
    DeviceNotFoundError,
    MicrophoneError,
    NoMicrophoneFoundError,
    cleanup_recording,
    format_device_table,
    get_default_input_device,
    list_input_devices,
    select_input_device,
    validate_input_device,
    validate_wav_file,
)


class _FakeDefault:
    def __init__(self, input_id: int | None, output_id: int | None = 2) -> None:
        self.device = [input_id, output_id]


class _FakeRawInputStream:
    def __init__(
        self,
        *,
        samplerate: int,
        channels: int,
        dtype: str,
        device: int,
        callback: object,
        raise_on_start: Exception | None = None,
        emit_audio: bool = True,
    ) -> None:
        self.samplerate = samplerate
        self.channels = channels
        self.dtype = dtype
        self.device = device
        self.callback = callback
        self.raise_on_start = raise_on_start
        self.emit_audio = emit_audio
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self) -> None:
        if self.raise_on_start is not None:
            raise self.raise_on_start
        self.started = True
        if self.emit_audio:
            # Emit 1600 silent int16 frames (0.1s at 16kHz) synchronously for deterministic tests.
            pcm = b"\x00\x00" * (1600 * self.channels)
            self.callback(pcm, 1600, None, None)  # type: ignore[operator]

    def stop(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.closed = True


class _FakeAudioBackend:
    """In-memory mock replacement for sounddevice; requires no microphone hardware."""

    def __init__(
        self,
        devices: list[dict[str, object]] | None = None,
        default_input_id: int | None = 1,
        *,
        check_error: Exception | None = None,
        stream_start_error: Exception | None = None,
        emit_audio: bool = True,
    ) -> None:
        self._devices = devices if devices is not None else [
            {"index": 0, "name": "Speakers (Realtek)", "max_input_channels": 0, "default_samplerate": 48000.0, "hostapi": 0},
            {"index": 1, "name": "Laptop Mic Array", "max_input_channels": 2, "default_samplerate": 16000.0, "hostapi": 0},
            {"index": 2, "name": "USB Headset Mic", "max_input_channels": 1, "default_samplerate": 44100.0, "hostapi": 1},
        ]
        self.default = _FakeDefault(default_input_id)
        self._check_error = check_error
        self._stream_start_error = stream_start_error
        self._emit_audio = emit_audio
        self.last_stream: _FakeRawInputStream | None = None

    def query_devices(self) -> list[dict[str, object]]:
        return list(self._devices)

    def query_hostapis(self) -> list[dict[str, object]]:
        return [{"name": "MME"}, {"name": "Windows WASAPI"}]

    def check_input_settings(self, **kwargs: object) -> None:
        if self._check_error is not None:
            raise self._check_error

    def RawInputStream(
        self,
        *,
        samplerate: int,
        channels: int,
        dtype: str,
        device: int,
        callback: object,
    ) -> _FakeRawInputStream:
        stream = _FakeRawInputStream(
            samplerate=samplerate,
            channels=channels,
            dtype=dtype,
            device=device,
            callback=callback,
            raise_on_start=self._stream_start_error,
            emit_audio=self._emit_audio,
        )
        self.last_stream = stream
        return stream


class TestDay4AudioConfig(unittest.TestCase):
    """Verify AudioConfig defaults, env loading, and validation."""

    def test_audio_config_defaults_and_env_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(
                env_file=Path(tmp) / ".env.missing",
                environ={
                    "KAREN_AUDIO_INPUT_DEVICE": "2",
                    "KAREN_AUDIO_SAMPLE_RATE": "44100",
                    "KAREN_AUDIO_CHANNELS": "2",
                    "KAREN_AUDIO_DEFAULT_DURATION_SECONDS": "4.5",
                    "KAREN_AUDIO_MAX_DURATION_SECONDS": "20.0",
                    "KAREN_AUDIO_OUTPUT_DIR": "custom_audio",
                },
            )
            self.assertEqual(cfg.audio.input_device, 2)
            self.assertEqual(cfg.audio.sample_rate, 44100)
            self.assertEqual(cfg.audio.channels, 2)
            self.assertEqual(cfg.audio.default_duration_seconds, 4.5)
            self.assertEqual(cfg.audio.max_duration_seconds, 20.0)
            self.assertEqual(cfg.audio.output_dir, Path("custom_audio"))

    def test_invalid_audio_config_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            AudioConfig(sample_rate=100)
        with self.assertRaises(ValueError):
            AudioConfig(channels=4)
        with self.assertRaises(ValueError):
            AudioConfig(sample_width_bytes=4)
        with self.assertRaises(ValueError):
            AudioConfig(max_duration_seconds=0)
        with self.assertRaises(ValueError):
            AudioConfig(default_duration_seconds=10.0, max_duration_seconds=5.0)
        with self.assertRaises(ValueError):
            AudioConfig(output_dir=Path(""))


class TestDay4MicrophoneAndRecorder(unittest.TestCase):
    """Verify microphone discovery, validation, and bounded WAV recording."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_device_discovery_and_table_formatting(self) -> None:
        backend = _FakeAudioBackend()
        devices = list_input_devices(backend=backend)
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0].id, 1)
        self.assertTrue(devices[0].is_default)
        self.assertEqual(devices[1].id, 2)
        self.assertFalse(devices[1].is_default)

        default_dev = get_default_input_device(backend=backend)
        self.assertIsNotNone(default_dev)
        assert default_dev is not None
        self.assertEqual(default_dev.id, 1)

        table = format_device_table(devices)
        self.assertIn("Laptop Mic Array", table)
        self.assertIn("USB Headset Mic", table)

    def test_missing_microphone_handled_gracefully(self) -> None:
        backend = _FakeAudioBackend(devices=[], default_input_id=None)
        self.assertEqual(list_input_devices(backend=backend), [])
        self.assertIsNone(get_default_input_device(backend=backend))
        with self.assertRaises(NoMicrophoneFoundError):
            select_input_device(None, backend=backend)

    def test_device_selection_and_validation_errors(self) -> None:
        backend = _FakeAudioBackend()
        self.assertEqual(select_input_device(2, backend=backend).name, "USB Headset Mic")
        self.assertEqual(select_input_device("headset", backend=backend).id, 2)

        with self.assertRaises(DeviceNotFoundError):
            select_input_device(99, backend=backend)
        with self.assertRaises(DeviceNotFoundError):
            select_input_device("Nonexistent Mic", backend=backend)

        # Requesting stereo on mono-only device id=2
        with self.assertRaises(MicrophoneError):
            validate_input_device(2, sample_rate=16000, channels=2, backend=backend)

        # Hardware format rejection
        bad_hw = _FakeAudioBackend(check_error=RuntimeError("Unsupported sample rate"))
        with self.assertRaises(MicrophoneError):
            validate_input_device(1, sample_rate=16000, channels=1, backend=bad_hw)

    def test_explicit_consent_required_and_duration_limit_enforced(self) -> None:
        backend = _FakeAudioBackend()
        recorder = AudioRecorder(
            AudioConfig(default_duration_seconds=0.1, max_duration_seconds=1.0),
            backend=backend,
            base_dir=self.root,
        )
        with self.assertRaises(AudioRecordingError):
            recorder.start_recording(explicit_user_consent=False)

        with self.assertRaises(ValueError):
            recorder.start_recording(duration_seconds=5.0, explicit_user_consent=True)

        with self.assertRaises(ValueError):
            recorder.start_recording(duration_seconds=0.0, explicit_user_consent=True)

    def test_start_stop_recording_and_wav_validation(self) -> None:
        backend = _FakeAudioBackend()
        recorder = AudioRecorder(
            AudioConfig(sample_rate=16000, channels=1, default_duration_seconds=0.1, max_duration_seconds=5.0),
            backend=backend,
            base_dir=self.root,
        )
        out_path = recorder.start_recording(duration_seconds=1.0, explicit_user_consent=True)
        self.assertTrue(recorder.is_recording)
        self.assertEqual(recorder.status, "recording")

        result = recorder.stop_recording()
        self.assertFalse(recorder.is_recording)
        self.assertEqual(recorder.status, "completed")
        self.assertEqual(result.file_path, out_path)
        self.assertTrue(result.file_path.is_file())
        self.assertEqual(result.frame_count, 1600)
        self.assertEqual(result.sample_rate, 16000)
        self.assertEqual(result.channels, 1)

        stats = validate_wav_file(result.file_path, expected_sample_rate=16000, expected_channels=1)
        self.assertEqual(stats["frame_count"], 1600)

        self.assertTrue(cleanup_recording(result.file_path))
        self.assertFalse(result.file_path.exists())

    def test_wav_validation_failures(self) -> None:
        missing = self.root / "missing.wav"
        with self.assertRaises(AudioValidationError):
            validate_wav_file(missing)

        empty = self.root / "empty.wav"
        empty.write_bytes(b"")
        with self.assertRaises(AudioValidationError):
            validate_wav_file(empty)

        valid_wav = self.root / "valid.wav"
        with wave.open(str(valid_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 100)

        with self.assertRaises(AudioValidationError):
            validate_wav_file(valid_wav, expected_sample_rate=44100)
        with self.assertRaises(AudioValidationError):
            validate_wav_file(valid_wav, expected_channels=2)

    def test_permission_and_empty_capture_errors(self) -> None:
        perm_backend = _FakeAudioBackend(stream_start_error=PermissionError("Access denied"))
        recorder = AudioRecorder(AudioConfig(default_duration_seconds=0.2), backend=perm_backend, base_dir=self.root)
        with self.assertRaises(AudioRecordingError):
            recorder.start_recording(explicit_user_consent=True)
        self.assertEqual(recorder.status, "error")

        empty_backend = _FakeAudioBackend(emit_audio=False)
        recorder2 = AudioRecorder(AudioConfig(default_duration_seconds=0.2), backend=empty_backend, base_dir=self.root)
        recorder2.start_recording(explicit_user_consent=True)
        with self.assertRaises(AudioRecordingError):
            recorder2.stop_recording()
        self.assertEqual(recorder2.status, "error")

    def test_stream_stop_failure_still_closes_handle(self) -> None:
        backend = _FakeAudioBackend()
        recorder = AudioRecorder(AudioConfig(default_duration_seconds=0.2), backend=backend, base_dir=self.root)
        recorder.start_recording(explicit_user_consent=True)
        assert backend.last_stream is not None

        def _fail_stop() -> None:
            raise RuntimeError("Hardware disconnect")

        backend.last_stream.stop = _fail_stop  # type: ignore[method-assign]
        with self.assertRaises(AudioRecordingError):
            recorder.stop_recording()
        self.assertTrue(backend.last_stream.closed)
        self.assertEqual(recorder.status, "error")


if __name__ == "__main__":
    unittest.main()
