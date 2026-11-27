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
    model: str = "llama3.1:8b"
    timeout_seconds: int = 60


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
        model=merged.get("KAREN_OLLAMA_MODEL", "llama3.1:8b"),
        timeout_seconds=_parse_int(
            merged.get("KAREN_LOCAL_AI_TIMEOUT_SECONDS", "60"),
            "KAREN_LOCAL_AI_TIMEOUT_SECONDS",
        ),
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
