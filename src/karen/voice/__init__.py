"""Voice processing module for KAREN.

Provides microphone discovery/validation and explicitly initiated,
bounded-duration WAV recording.

Status:
    Day 4: microphone input and WAV recording.
    Day 8: offline text-to-speech (female voice) and speech-to-text using the
    built-in Windows engines, plus a governed push-to-talk voice pipeline.
    "Hey KAREN" wake-word detection is not yet implemented.
"""

from karen.voice._powershell import SpeechError, SpeechTimeoutError, SpeechUnavailableError

from karen.voice.microphone import (
    AudioDeviceInfo,
    DeviceNotFoundError,
    MicrophoneError,
    NoMicrophoneFoundError,
    format_device_table,
    get_default_input_device,
    list_input_devices,
    select_input_device,
    validate_input_device,
)
from karen.voice.recorder import (
    AudioRecorder,
    AudioRecordingError,
    AudioValidationError,
    RecordingResult,
    cleanup_recording,
    validate_wav_file,
)

from karen.voice.stt import NoSpeechDetectedError, STTEngine, Transcription, WindowsSTT
from karen.voice.tts import TTSEngine, VoiceInfo, WindowsTTS, prepare_speech_text
from karen.voice.whisper_stt import WhisperSTT, create_stt_engine, whisper_model_present

__all__ = [
    "NoSpeechDetectedError", "STTEngine", "SpeechError", "SpeechTimeoutError",
    "SpeechUnavailableError", "TTSEngine", "Transcription", "VoiceInfo", "WindowsSTT",
    "WindowsTTS", "prepare_speech_text", "WhisperSTT", "create_stt_engine", "whisper_model_present",
    "AudioDeviceInfo",
    "AudioRecorder",
    "AudioRecordingError",
    "AudioValidationError",
    "DeviceNotFoundError",
    "MicrophoneError",
    "NoMicrophoneFoundError",
    "RecordingResult",
    "cleanup_recording",
    "format_device_table",
    "get_default_input_device",
    "list_input_devices",
    "select_input_device",
    "validate_input_device",
    "validate_wav_file",
]
