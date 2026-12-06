"""Centralized configuration for KAREN.

Provides strongly typed configuration dataclasses and environment-variable
loading using only the Python 3.11 standard library.

Note:
    Voice settings (`preferred_voice`, `wake_word`, `activation_mode`) represent
    target user preferences only. Female TTS synthesis and wake-word detection
    are not operational until the voice subsystem is implemented and tested.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import os
from pathlib import Path
from typing import Mapping

VALID_PERSONALITIES = ("balanced", "professional", "friendly", "concise")
VALID_VOICES = ("female", "male", "neutral")
VALID_ACTIVATION_MODES = ("manual", "wake_word", "both")
VALID_AI_MODES = ("auto", "local", "cloud")
VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
VALID_STT_ENGINES = ("auto", "whisper", "windows")
VALID_WHISPER_COMPUTE_TYPES = ("int8", "int8_float32", "float32")
VALID_VOICE_CONFIRM = ("auto", "always", "never")
MIN_AUDIO_SAMPLE_RATE = 8000
MAX_AUDIO_SAMPLE_RATE = 192000
MAX_RECORDING_DURATION_LIMIT_SECONDS = 300.0
DEFAULT_USER_PROFILE = "The user is a B.Tech Cyber Security and Digital Forensics student."


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Parse key=value pairs from a .env file without external dependencies."""
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _parse_int(raw: str, field_name: str) -> int:
    """Parse an integer setting with a clear validation error."""
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid integer for {field_name}: {raw!r}") from exc


def _parse_float(raw: str, field_name: str) -> float:
    """Parse a float setting with a clear validation error."""
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid float for {field_name}: {raw!r}") from exc


def _parse_optional_device(raw: str | None) -> int | str | None:
    """Parse KAREN_AUDIO_INPUT_DEVICE into None, an int index, or a device name."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if cleaned.isdigit():
        return int(cleaned)
    return cleaned


def _validate_choice(value: str, allowed: tuple[str, ...], field_name: str) -> str:
    """Ensure a configuration option matches its allowed values."""
    if value not in allowed:
        options = ", ".join(allowed)
        raise ValueError(f"Invalid {field_name} {value!r}; expected one of: {options}")
    return value


@dataclass(frozen=True, slots=True)
class LocalModelConfig:
    """Configuration for the local AI inference backend (Ollama)."""

    provider: str = "ollama"
    base_url: str = "http://localhost:11434"
    model: str = "llama3.2:3b"
    timeout_seconds: int = 60
    num_ctx: int = 8192          # context window sent to Ollama (its default is much smaller)
    keep_alive: str = "30m"      # keep the model loaded between turns (avoids cold starts)


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    """Configuration for persistent SQLite storage."""

    path: Path = Path("data/karen.db")


@dataclass(frozen=True, slots=True)
class LoggingConfig:
    """Configuration for application and audit logging."""

    level: str = "INFO"
    directory: Path = Path("logs")
    file_name: str = "karen.log"
    console_enabled: bool = True

    @property
    def log_file_path(self) -> Path:
        """Return the full path to the primary log file."""
        return self.directory / self.file_name


@dataclass(frozen=True, slots=True)
class AudioConfig:
    """Configuration for microphone selection and bounded WAV recording."""

    input_device: int | str | None = None
    sample_rate: int = 16000
    channels: int = 1
    sample_width_bytes: int = 2
    default_duration_seconds: float = 5.0
    max_duration_seconds: float = 30.0
    output_dir: Path = Path("data/recordings")

    def __post_init__(self) -> None:
        if (
            isinstance(self.sample_rate, bool)
            or not isinstance(self.sample_rate, int)
            or not (MIN_AUDIO_SAMPLE_RATE <= self.sample_rate <= MAX_AUDIO_SAMPLE_RATE)
        ):
            raise ValueError(
                f"audio.sample_rate must be between {MIN_AUDIO_SAMPLE_RATE} and "
                f"{MAX_AUDIO_SAMPLE_RATE}, got {self.sample_rate!r}"
            )
        if isinstance(self.channels, bool) or self.channels not in (1, 2):
            raise ValueError(f"audio.channels must be 1 or 2, got {self.channels!r}")
        if self.sample_width_bytes != 2:
            raise ValueError(
                f"audio.sample_width_bytes must be 2 (16-bit PCM), got {self.sample_width_bytes!r}"
            )
        if self.max_duration_seconds <= 0 or self.max_duration_seconds > MAX_RECORDING_DURATION_LIMIT_SECONDS:
            raise ValueError(
                f"audio.max_duration_seconds must be > 0 and <= {MAX_RECORDING_DURATION_LIMIT_SECONDS}, "
                f"got {self.max_duration_seconds!r}"
            )
        if (
            self.default_duration_seconds <= 0
            or self.default_duration_seconds > self.max_duration_seconds
        ):
            raise ValueError(
                "audio.default_duration_seconds must be > 0 and <= audio.max_duration_seconds"
            )
        raw_out = str(self.output_dir).strip()
        if not raw_out or raw_out == ".":
            raise ValueError("audio.output_dir must not be empty")


@dataclass(frozen=True, slots=True)
class ConversationConfig:
    """Day 6: conversation context, prompt and response limits for the AI layer.

    Attributes:
        max_history_messages:   Most recent stored messages considered as context.
        max_context_chars:      Character budget for history sent to the model.
        max_user_message_chars: Longest accepted user message.
        max_response_chars:     Longest model reply kept (longer replies are truncated).
        user_profile:           Short, non-sensitive description of the user for the prompt.
        system_prompt_extra:    Optional extra instructions appended to the system prompt.
    """

    max_history_messages: int = 20
    max_context_chars: int = 12000
    max_user_message_chars: int = 4000
    max_response_chars: int = 8000
    user_profile: str = DEFAULT_USER_PROFILE
    system_prompt_extra: str = ""

    def __post_init__(self) -> None:
        for name in ("max_history_messages", "max_context_chars",
                     "max_user_message_chars", "max_response_chars"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"conversation.{name} must be a positive integer, got {value!r}")
        if self.max_history_messages > 500:
            raise ValueError("conversation.max_history_messages must be <= 500")
        if len(self.user_profile) > 500:
            raise ValueError("conversation.user_profile must be <= 500 characters")
        if len(self.system_prompt_extra) > 2000:
            raise ValueError("conversation.system_prompt_extra must be <= 2000 characters")


@dataclass(frozen=True, slots=True)
class SpeechConfig:
    """Day 8: text-to-speech and speech-to-text settings (built-in Windows engines).

    Attributes:
        tts_voice:          Exact voice name; empty = choose by preferred_voice gender.
        tts_rate:           Speaking rate, -10 (slow) .. 10 (fast).
        tts_volume:         0 .. 100.
        tts_max_chars:      Longest text spoken in one reply (rest is skipped).
        stt_culture:        Recognizer language, e.g. "en-US".
        timeout_seconds:    Upper bound for one speech operation.
        keep_recordings:    Keep push-to-talk WAV files after transcription.
        speak_replies:      Speak chat replies aloud by default.
        stt_engine:         "auto" (Whisper if installed, else Windows), "whisper", "windows".
        whisper_model_dir:  Local faster-whisper model directory (never downloaded at runtime).
        whisper_compute_type: CPU precision ("int8" is fastest).
        whisper_beam_size:  Decoding beam size (1-10).
        vad_silence_seconds:   Day 9 - quiet time that ends a spoken turn.
        vad_no_speech_timeout: Day 9 - give up if nothing is said for this long.
        voice_confirm:      Day 9 - "auto" (ask only below the confidence threshold),
                            "always" or "never" before sending a transcript.
        auto_send_confidence: Day 9 - threshold for voice_confirm="auto".
    """

    tts_voice: str = ""
    tts_rate: int = 0
    tts_volume: int = 100
    tts_max_chars: int = 1500
    stt_culture: str = "en-US"
    timeout_seconds: int = 120
    keep_recordings: bool = False
    speak_replies: bool = False
    stt_engine: str = "auto"
    whisper_model_dir: Path = Path("models/whisper/small.en")
    whisper_compute_type: str = "int8"
    whisper_beam_size: int = 5
    whisper_hotwords: str = ""
    vad_silence_seconds: float = 0.9
    vad_no_speech_timeout: float = 6.0
    voice_confirm: str = "auto"
    auto_send_confidence: float = 0.75

    def __post_init__(self) -> None:
        _validate_choice(self.voice_confirm, VALID_VOICE_CONFIRM, "speech.voice_confirm")
        if not 0.0 <= self.auto_send_confidence <= 1.0:
            raise ValueError("speech.auto_send_confidence must be between 0 and 1")
        if not 0.2 <= self.vad_silence_seconds <= 5.0:
            raise ValueError("speech.vad_silence_seconds must be between 0.2 and 5.0")
        if not 1.0 <= self.vad_no_speech_timeout <= 60.0:
            raise ValueError("speech.vad_no_speech_timeout must be between 1 and 60")
        _validate_choice(self.stt_engine, VALID_STT_ENGINES, "speech.stt_engine")
        _validate_choice(self.whisper_compute_type, VALID_WHISPER_COMPUTE_TYPES, "speech.whisper_compute_type")
        if isinstance(self.whisper_beam_size, bool) or not isinstance(self.whisper_beam_size, int) \
                or not 1 <= self.whisper_beam_size <= 10:
            raise ValueError("speech.whisper_beam_size must be between 1 and 10")
        if not str(self.whisper_model_dir).strip() or str(self.whisper_model_dir) == ".":
            raise ValueError("speech.whisper_model_dir must not be empty")
        if isinstance(self.tts_rate, bool) or not isinstance(self.tts_rate, int) or not -10 <= self.tts_rate <= 10:
            raise ValueError(f"speech.tts_rate must be an integer between -10 and 10, got {self.tts_rate!r}")
        if isinstance(self.tts_volume, bool) or not isinstance(self.tts_volume, int) or not 0 <= self.tts_volume <= 100:
            raise ValueError(f"speech.tts_volume must be an integer between 0 and 100, got {self.tts_volume!r}")
        if not isinstance(self.tts_max_chars, int) or not 1 <= self.tts_max_chars <= 20000:
            raise ValueError("speech.tts_max_chars must be between 1 and 20000")
        if not isinstance(self.timeout_seconds, int) or not 1 <= self.timeout_seconds <= 3600:
            raise ValueError("speech.timeout_seconds must be between 1 and 3600")
        culture = self.stt_culture.strip()
        if not culture or len(culture) > 20 or not all(c.isalnum() or c == "-" for c in culture):
            raise ValueError(f"speech.stt_culture is invalid: {self.stt_culture!r}")
        if len(self.tts_voice) > 200:
            raise ValueError("speech.tts_voice must be at most 200 characters")


def _default_hotwords() -> str:
    from karen.voice.whisper_stt import DEFAULT_HOTWORDS
    return DEFAULT_HOTWORDS


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True, slots=True)
class KarenConfig:
    """Top-level centralized configuration for the KAREN assistant."""

    assistant_name: str = "KAREN"
    personality: str = "balanced"
    preferred_voice: str = "female"
    activation_mode: str = "both"
    wake_word: str = "Hey KAREN"
    ai_mode: str = "auto"
    local_model: LocalModelConfig = field(default_factory=LocalModelConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    conversation: ConversationConfig = field(default_factory=ConversationConfig)
    speech: SpeechConfig = field(default_factory=SpeechConfig)

    def __post_init__(self) -> None:
        if not self.assistant_name.strip():
            raise ValueError("assistant_name must not be empty")
        if not self.wake_word.strip():
            raise ValueError("wake_word must not be empty")
        _validate_choice(self.personality, VALID_PERSONALITIES, "personality")
        _validate_choice(self.preferred_voice, VALID_VOICES, "preferred_voice")
        _validate_choice(self.activation_mode, VALID_ACTIVATION_MODES, "activation_mode")
        _validate_choice(self.ai_mode, VALID_AI_MODES, "ai_mode")
        _validate_choice(self.logging.level, VALID_LOG_LEVELS, "logging.level")
        if self.local_model.timeout_seconds <= 0:
            raise ValueError("local_model.timeout_seconds must be positive")
        if not 512 <= self.local_model.num_ctx <= 131072:
            raise ValueError("local_model.num_ctx must be between 512 and 131072")


def load_config(
    env_file: Path | str | None = None,
    environ: Mapping[str, str] | None = None,
) -> KarenConfig:
    """Load KAREN configuration from defaults, optional .env file, and environment.

    Precedence (highest to lowest):
        1. Process environment variables (`environ` or `os.environ`)
        2. `.env` file values (when present)
        3. Built-in Day 1 defaults
    """
    env_path = Path(env_file) if env_file is not None else Path(".env")
    merged: dict[str, str] = _parse_env_file(env_path)
    source_env = os.environ if environ is None else environ
    merged.update(source_env)

    local_model = LocalModelConfig(
        provider=merged.get("KAREN_LOCAL_PROVIDER", "ollama"),
        base_url=merged.get("KAREN_OLLAMA_BASE_URL", "http://localhost:11434"),
        model=merged.get("KAREN_OLLAMA_MODEL", "llama3.2:3b"),
        timeout_seconds=_parse_int(
            merged.get("KAREN_LOCAL_AI_TIMEOUT_SECONDS", "60"),
            "KAREN_LOCAL_AI_TIMEOUT_SECONDS",
        ),
        num_ctx=_parse_int(merged.get("KAREN_OLLAMA_NUM_CTX", "8192"), "KAREN_OLLAMA_NUM_CTX"),
        keep_alive=merged.get("KAREN_OLLAMA_KEEP_ALIVE", "30m").strip() or "30m",
    )

    database = DatabaseConfig(
        path=Path(merged.get("KAREN_DB_PATH", "data/karen.db")),
    )

    log_cfg = LoggingConfig(
        level=merged.get("KAREN_LOG_LEVEL", "INFO").upper(),
        directory=Path(merged.get("KAREN_LOG_DIR", "logs")),
        file_name=merged.get("KAREN_LOG_FILE", "karen.log"),
        console_enabled=merged.get("KAREN_LOG_CONSOLE", "true").lower()
        in ("1", "true", "yes", "on"),
    )

    audio_cfg = AudioConfig(
        input_device=_parse_optional_device(merged.get("KAREN_AUDIO_INPUT_DEVICE")),
        sample_rate=_parse_int(
            merged.get("KAREN_AUDIO_SAMPLE_RATE", "16000"),
            "KAREN_AUDIO_SAMPLE_RATE",
        ),
        channels=_parse_int(
            merged.get("KAREN_AUDIO_CHANNELS", "1"),
            "KAREN_AUDIO_CHANNELS",
        ),
        default_duration_seconds=_parse_float(
            merged.get("KAREN_AUDIO_DEFAULT_DURATION_SECONDS", "5.0"),
            "KAREN_AUDIO_DEFAULT_DURATION_SECONDS",
        ),
        max_duration_seconds=_parse_float(
            merged.get("KAREN_AUDIO_MAX_DURATION_SECONDS", "30.0"),
            "KAREN_AUDIO_MAX_DURATION_SECONDS",
        ),
        output_dir=Path(merged.get("KAREN_AUDIO_OUTPUT_DIR", "data/recordings")),
    )

    conversation_cfg = ConversationConfig(
        max_history_messages=_parse_int(
            merged.get("KAREN_MAX_HISTORY_MESSAGES", "20"), "KAREN_MAX_HISTORY_MESSAGES"
        ),
        max_context_chars=_parse_int(
            merged.get("KAREN_MAX_CONTEXT_CHARS", "12000"), "KAREN_MAX_CONTEXT_CHARS"
        ),
        max_user_message_chars=_parse_int(
            merged.get("KAREN_MAX_USER_MESSAGE_CHARS", "4000"), "KAREN_MAX_USER_MESSAGE_CHARS"
        ),
        max_response_chars=_parse_int(
            merged.get("KAREN_MAX_RESPONSE_CHARS", "8000"), "KAREN_MAX_RESPONSE_CHARS"
        ),
        user_profile=merged.get("KAREN_USER_PROFILE", DEFAULT_USER_PROFILE).strip(),
        system_prompt_extra=merged.get("KAREN_SYSTEM_PROMPT_EXTRA", "").strip(),
    )

    speech_cfg = SpeechConfig(
        tts_voice=merged.get("KAREN_TTS_VOICE", "").strip(),
        tts_rate=_parse_int(merged.get("KAREN_TTS_RATE", "0"), "KAREN_TTS_RATE"),
        tts_volume=_parse_int(merged.get("KAREN_TTS_VOLUME", "100"), "KAREN_TTS_VOLUME"),
        tts_max_chars=_parse_int(merged.get("KAREN_TTS_MAX_CHARS", "1500"), "KAREN_TTS_MAX_CHARS"),
        stt_culture=merged.get("KAREN_STT_CULTURE", "en-US").strip(),
        timeout_seconds=_parse_int(
            merged.get("KAREN_SPEECH_TIMEOUT_SECONDS", "120"), "KAREN_SPEECH_TIMEOUT_SECONDS"
        ),
        keep_recordings=_parse_bool(merged.get("KAREN_KEEP_RECORDINGS", "false")),
        speak_replies=_parse_bool(merged.get("KAREN_SPEAK_REPLIES", "false")),
        stt_engine=merged.get("KAREN_STT_ENGINE", "auto").strip().lower(),
        whisper_model_dir=Path(merged.get("KAREN_WHISPER_MODEL_DIR", "models/whisper/small.en").strip()),
        whisper_hotwords=merged.get("KAREN_WHISPER_HOTWORDS", "").strip() or _default_hotwords(),
        whisper_compute_type=merged.get("KAREN_WHISPER_COMPUTE_TYPE", "int8").strip().lower(),
        whisper_beam_size=_parse_int(merged.get("KAREN_WHISPER_BEAM_SIZE", "5"), "KAREN_WHISPER_BEAM_SIZE"),
        vad_silence_seconds=_parse_float(
            merged.get("KAREN_VAD_SILENCE_SECONDS", "0.9"), "KAREN_VAD_SILENCE_SECONDS"),
        vad_no_speech_timeout=_parse_float(
            merged.get("KAREN_VAD_NO_SPEECH_TIMEOUT", "6"), "KAREN_VAD_NO_SPEECH_TIMEOUT"),
        voice_confirm=merged.get("KAREN_VOICE_CONFIRM", "auto").strip().lower(),
        auto_send_confidence=_parse_float(
            merged.get("KAREN_VOICE_AUTO_SEND_CONFIDENCE", "0.75"), "KAREN_VOICE_AUTO_SEND_CONFIDENCE"),
    )

    return KarenConfig(
        assistant_name=merged.get("KAREN_ASSISTANT_NAME", "KAREN"),
        personality=merged.get("KAREN_PERSONALITY", "balanced").lower(),
        preferred_voice=merged.get("KAREN_PREFERRED_VOICE", "female").lower(),
        activation_mode=merged.get("KAREN_ACTIVATION_MODE", "both").lower(),
        wake_word=merged.get("KAREN_WAKE_WORD", "Hey KAREN"),
        ai_mode=merged.get("KAREN_AI_MODE", "auto").lower(),
        local_model=local_model,
        database=database,
        logging=log_cfg,
        audio=audio_cfg,
        conversation=conversation_cfg,
        speech=speech_cfg,
    )


def configure_logging(config: LoggingConfig, *, enable_file: bool = False) -> logging.Logger:
    """Configure and return the root `karen` logger."""
    logger = logging.getLogger("karen")
    logger.setLevel(getattr(logging, config.level))
    logger.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if config.console_enabled:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    if enable_file:
        config.directory.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(config.log_file_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger
