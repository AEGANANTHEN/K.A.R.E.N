"""Exception hierarchy for KAREN's AI layer."""

from __future__ import annotations


class AIError(RuntimeError):
    """Base class for all AI provider failures."""


class AIConnectionError(AIError):
    """The AI backend could not be reached (not installed / not running)."""


class AITimeoutError(AIError):
    """The AI backend did not answer within the configured timeout."""


class AIModelNotFoundError(AIError):
    """The configured model is not available on the backend."""


class AIResponseError(AIError):
    """The backend returned an error status or a malformed/empty response."""


class AIInputError(AIError, ValueError):
    """The prompt or message list passed to the provider is invalid."""


class AIEmptyResponseError(AIResponseError):
    """The backend answered successfully but the reply contained no text (Day 6)."""
