"""Provider-neutral AI interfaces (local now, cloud in Phase 3)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

TokenCallback = Callable[[str], None]

VALID_CHAT_ROLES = ("system", "user", "assistant")


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """One message sent to a model."""

    role: str
    content: str

    def __post_init__(self) -> None:
        if self.role not in VALID_CHAT_ROLES:
            raise ValueError(f"Invalid chat role {self.role!r}")
        if not isinstance(self.content, str) or not self.content.strip():
            raise ValueError("Chat message content must be a non-empty string")


@dataclass(frozen=True, slots=True)
class AIResponse:
    """A generated reply plus non-sensitive metadata."""

    text: str
    model: str
    provider: str
    duration_seconds: float = 0.0


class AIProvider(ABC):
    """Abstract base class every AI backend implements."""

    name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True when the backend is reachable (never raises)."""

    @abstractmethod
    def list_models(self) -> list[str]:
        """Return the names of models installed on the backend."""

    @abstractmethod
    def check_model(self) -> None:
        """Raise an AIError subclass if the configured model cannot be used."""

    @abstractmethod
    def generate(self, messages: list[ChatMessage]) -> AIResponse:
        """Generate a reply for the ordered message list."""

    def generate_stream(self, messages: list[ChatMessage], on_token: TokenCallback) -> AIResponse:
        """Generate a reply, calling ``on_token`` with text chunks as they arrive (Day 7).

        Default implementation for providers without native streaming: generate
        the full reply and deliver it as a single chunk.
        """
        response = self.generate(messages)
        on_token(response.text)
        return response

    def close(self) -> None:  # pragma: no cover - default no-op
        """Release resources. Safe to call repeatedly."""
