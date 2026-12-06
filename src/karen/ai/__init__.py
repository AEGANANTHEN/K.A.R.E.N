"""AI layer for KAREN.

Day 5: local Ollama provider, provider interface and error types.
Day 6: orchestration (AIOrchestrator), centralized prompts (PromptManager),
       conversation context selection (ContextBuilder) and structured results
       (AIResult).
Cloud providers and the auto/local/cloud router arrive in Phase 3.
"""

from karen.ai.context import ContextBuilder, ContextWindow
from karen.ai.errors import (
    AIConnectionError,
    AIEmptyResponseError,
    AIError,
    AIInputError,
    AIModelNotFoundError,
    AIResponseError,
    AITimeoutError,
)
from karen.ai.models import USER_FACING_ERRORS, AIErrorKind, AIResult
from karen.ai.ollama import OllamaProvider
from karen.ai.orchestrator import AIOrchestrator
from karen.ai.prompts import PromptManager, PromptTemplates, build_system_prompt
from karen.ai.provider import AIProvider, AIResponse, ChatMessage

__all__ = [
    "AIConnectionError", "AIEmptyResponseError", "AIError", "AIErrorKind", "AIInputError",
    "AIModelNotFoundError", "AIOrchestrator", "AIProvider", "AIResponse", "AIResponseError",
    "AIResult", "AITimeoutError", "ChatMessage", "ContextBuilder", "ContextWindow",
    "OllamaProvider", "PromptManager", "PromptTemplates", "USER_FACING_ERRORS",
    "build_system_prompt",
]
