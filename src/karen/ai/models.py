"""Structured result types for KAREN's AI orchestration layer (Day 6)."""

from __future__ import annotations

from dataclasses import dataclass


class AIErrorKind:
    """Canonical, stable error categories reported in :class:`AIResult`."""

    INVALID_INPUT = "invalid_input"
    AI_UNAVAILABLE = "ai_unavailable"
    MODEL_UNAVAILABLE = "model_unavailable"
    TIMEOUT = "timeout"
    EMPTY_RESPONSE = "empty_response"
    PROVIDER_ERROR = "provider_error"
    PERSISTENCE_FAILED = "persistence_failed"
    CONTEXT_UNAVAILABLE = "context_unavailable"


# User-facing messages per error kind. They never contain exception details,
# hostnames, credentials or message content.
USER_FACING_ERRORS: dict[str, str] = {
    AIErrorKind.INVALID_INPUT: "Your message could not be processed. Please send non-empty text.",
    AIErrorKind.AI_UNAVAILABLE: "The local AI service (Ollama) is not reachable. Is it running?",
    AIErrorKind.MODEL_UNAVAILABLE: "The configured AI model is not installed or could not be loaded.",
    AIErrorKind.TIMEOUT: "The AI model took too long to answer. Please try again.",
    AIErrorKind.EMPTY_RESPONSE: "The AI model returned an empty answer. Please try again.",
    AIErrorKind.PROVIDER_ERROR: "The AI provider reported an unexpected error.",
    AIErrorKind.PERSISTENCE_FAILED: "The reply could not be saved, so nothing was stored for this turn.",
    AIErrorKind.CONTEXT_UNAVAILABLE: "The conversation history could not be loaded.",
}


@dataclass(frozen=True, slots=True)
class AIResult:
    """Outcome of one orchestrated AI turn.

    Attributes:
        success:               True when a reply was generated AND persisted.
        text:                  The processed reply ("" on failure).
        conversation_id:       Conversation the turn belongs to.
        provider / model:      Backend that produced (or failed to produce) the reply.
        error_kind:            One of :class:`AIErrorKind` on failure, else None.
        error_message:         Safe, user-facing description on failure, else None.
        user_message_id:       ID of the persisted user message (success only).
        assistant_message_id:  ID of the persisted assistant message (success only).
        context_messages:      Number of history messages sent to the model.
        context_truncated:     True when older history was left out due to limits.
        response_truncated:    True when the reply exceeded max_response_chars.
        duration_seconds:      Provider generation time.
    """

    success: bool
    text: str
    conversation_id: int
    provider: str
    model: str
    error_kind: str | None = None
    error_message: str | None = None
    user_message_id: int | None = None
    assistant_message_id: int | None = None
    context_messages: int = 0
    context_truncated: bool = False
    response_truncated: bool = False
    duration_seconds: float = 0.0

    @classmethod
    def failure(
        cls,
        kind: str,
        *,
        conversation_id: int,
        provider: str,
        model: str,
        context_messages: int = 0,
        context_truncated: bool = False,
    ) -> AIResult:
        """Build a failed result with the canonical user-facing message."""
        return cls(
            success=False,
            text="",
            conversation_id=conversation_id,
            provider=provider,
            model=model,
            error_kind=kind,
            error_message=USER_FACING_ERRORS.get(kind, USER_FACING_ERRORS[AIErrorKind.PROVIDER_ERROR]),
            context_messages=context_messages,
            context_truncated=context_truncated,
        )
