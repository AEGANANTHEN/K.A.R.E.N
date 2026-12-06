"""AI orchestration layer for KAREN (Day 6).

:class:`AIOrchestrator` runs one conversational turn end to end:

    validate input -> load bounded history -> build prompt -> call provider
    -> post-process reply -> persist user+assistant atomically -> AIResult

It never raises for expected failures; every outcome is an :class:`AIResult`
with ``success`` and a stable ``error_kind``. Governance (permission checks and
audit events) stays in :class:`karen.session.AssistantSession`, which is the
only supported entry point for user traffic.

Security
--------
- User messages and model replies are untrusted text. Replies are only cleaned,
  bounded and stored; they are never parsed into or executed as commands.
- Logs contain error kinds, counts and lengths only, never message content.
"""

from __future__ import annotations

import logging
import re

from karen.ai.context import ContextBuilder, ContextWindow
from karen.ai.errors import (
    AIConnectionError,
    AIEmptyResponseError,
    AIError,
    AIInputError,
    AIModelNotFoundError,
    AITimeoutError,
)
from karen.ai.models import AIErrorKind, AIResult
from karen.ai.prompts import PromptManager, clean_text, strip_control_chars
from karen.ai.provider import AIProvider, ChatMessage, TokenCallback
from karen.config import KarenConfig
from karen.memory.conversations import ConversationMemory, ConversationNotFoundError, Message
from karen.memory.database import DatabaseError

_TRUNCATION_NOTE = "\n\n[Response truncated]"


def _error_kind_for(exc: BaseException) -> str:
    if isinstance(exc, AIInputError):
        return AIErrorKind.INVALID_INPUT
    if isinstance(exc, AIConnectionError):
        return AIErrorKind.AI_UNAVAILABLE
    if isinstance(exc, AIModelNotFoundError):
        return AIErrorKind.MODEL_UNAVAILABLE
    if isinstance(exc, AITimeoutError):
        return AIErrorKind.TIMEOUT
    if isinstance(exc, AIEmptyResponseError):
        return AIErrorKind.EMPTY_RESPONSE
    return AIErrorKind.PROVIDER_ERROR


class AIOrchestrator:
    """Coordinates prompt, context, provider and persistence for a single turn."""

    def __init__(
        self,
        config: KarenConfig,
        provider: AIProvider,
        memory: ConversationMemory,
        *,
        prompts: PromptManager | None = None,
        context: ContextBuilder | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._config = config
        self._provider = provider
        self._memory = memory
        self._prompts = prompts or PromptManager(config)
        self._context = context or ContextBuilder(config.conversation)
        self._logger = logger or logging.getLogger("karen.ai.orchestrator")
        name = re.escape(config.assistant_name.strip() or "KAREN")
        self._label_re = re.compile(rf"^\s*(?:{name}|assistant)\s*:\s*", re.IGNORECASE)

    # -- introspection -------------------------------------------------
    @property
    def provider(self) -> AIProvider:
        return self._provider

    @property
    def prompts(self) -> PromptManager:
        return self._prompts

    @property
    def provider_name(self) -> str:
        return getattr(self._provider, "name", "unknown")

    @property
    def model_name(self) -> str:
        return str(getattr(self._provider, "model", self.provider_name))

    # -- building blocks ----------------------------------------------
    def build_messages(
        self, user_text: str, history: list[Message] | None = None
    ) -> tuple[list[ChatMessage], ContextWindow]:
        """Return the exact message list sent to the model plus context info."""
        system = self._prompts.system_prompt()
        window = self._context.build(history or [], reserved_chars=len(system) + len(user_text))
        messages = [ChatMessage("system", system), *window.messages, ChatMessage("user", user_text)]
        return messages, window

    def process_response(self, raw: str) -> tuple[str, bool]:
        """Clean an untrusted model reply. Returns (text, truncated)."""
        text = clean_text(raw if isinstance(raw, str) else "")
        text = self._label_re.sub("", text, count=1).strip()
        limit = self._config.conversation.max_response_chars
        if len(text) > limit:
            return text[: max(0, limit - len(_TRUNCATION_NOTE))].rstrip() + _TRUNCATION_NOTE, True
        return text, False

    # -- main entry point ----------------------------------------------
    def run_turn(
        self,
        conversation_id: int,
        user_input: str,
        *,
        include_history: bool = True,
        on_token: TokenCallback | None = None,
    ) -> AIResult:
        """Run one turn for an existing conversation. Never raises for expected failures.

        When ``on_token`` is given the reply is streamed (Day 7): each chunk is
        stripped of control characters (e.g. terminal escape sequences) before
        the callback sees it. Persistence still happens only after the complete
        reply has been received and validated.
        """
        provider, model = self.provider_name, self.model_name

        def fail(kind: str, window: ContextWindow | None = None) -> AIResult:
            self._logger.warning(
                "AI turn failed: conversation=%s kind=%s", conversation_id, kind
            )
            return AIResult.failure(
                kind,
                conversation_id=conversation_id,
                provider=provider,
                model=model,
                context_messages=len(window.messages) if window else 0,
                context_truncated=window.truncated if window else False,
            )

        # 1. validate input
        try:
            text = self._prompts.prepare_user_message(user_input)
        except AIInputError:
            return fail(AIErrorKind.INVALID_INPUT)

        # 2. load bounded history (the current message is not stored yet, so
        #    it can never appear twice in the prompt)
        history: list[Message] = []
        if include_history:
            try:
                history = self._memory.get_conversation_history(
                    conversation_id, limit=self._config.conversation.max_history_messages
                )
            except (DatabaseError, ConversationNotFoundError, ValueError):
                return fail(AIErrorKind.CONTEXT_UNAVAILABLE)

        # 3. build prompt
        messages, window = self.build_messages(text, history)

        # 4. call provider
        try:
            if on_token is None:
                reply = self._provider.generate(messages)
            else:
                def safe_token(chunk: str) -> None:
                    cleaned = strip_control_chars(chunk)
                    if cleaned:
                        try:
                            on_token(cleaned)
                        except Exception:  # noqa: BLE001 - a display bug must not lose the turn
                            self._logger.warning("Token callback failed (conversation=%s)", conversation_id)
                reply = self._provider.generate_stream(messages, safe_token)
        except AIError as exc:
            return fail(_error_kind_for(exc), window)
        except Exception:  # noqa: BLE001 - unexpected provider bug must not crash the session
            self._logger.exception("Unexpected provider failure (conversation=%s)", conversation_id)
            return fail(AIErrorKind.PROVIDER_ERROR, window)

        # 5. process response
        reply_text, truncated = self.process_response(getattr(reply, "text", ""))
        if not reply_text:
            return fail(AIErrorKind.EMPTY_RESPONSE, window)

        # 6. persist both turns atomically
        try:
            user_msg, assistant_msg = self._memory.save_exchange(conversation_id, text, reply_text)
        except (DatabaseError, ConversationNotFoundError, ValueError):
            return fail(AIErrorKind.PERSISTENCE_FAILED, window)

        self._logger.info(
            "AI turn ok: conversation=%s provider=%s model=%s context=%d/%d chars_in=%d chars_out=%d",
            conversation_id, reply.provider, reply.model, len(window.messages),
            window.available, len(text), len(reply_text),
        )
        return AIResult(
            success=True,
            text=reply_text,
            conversation_id=conversation_id,
            provider=reply.provider,
            model=reply.model,
            user_message_id=user_msg.id,
            assistant_message_id=assistant_msg.id,
            context_messages=len(window.messages),
            context_truncated=window.truncated,
            response_truncated=truncated,
            duration_seconds=reply.duration_seconds,
        )
