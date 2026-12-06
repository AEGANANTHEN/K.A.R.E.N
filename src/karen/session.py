"""Central assistant session coordinator for KAREN.

Integrates KarenConfig, DatabaseManager, ConversationMemory, PreferenceStore,
AuditLogger, and PermissionPolicy into a single lightweight session object.

Day 6: with an AI provider, turns are delegated to ``karen.ai.AIOrchestrator``
(prompting, bounded context, atomic persistence); governance stays here.

Day 3 scope
-----------
- Receives user messages and produces structured ResponseContext objects.
- Saves messages, loads history, retrieves preferences, evaluates permissions,
  and records audit events.
- Returns a ResponseContext with all relevant context for future LLM integration.
- Does NOT generate real AI responses, execute Windows commands, or perform
  desktop actions.  The ai_response field is intentionally left as a stub
  placeholder until the AI router is integrated (Day 4-5).

Security / privacy
-------------------
- Raw message content is never written to the audit trail.
- Sensitive config values are never logged.
- All database operations use parameterized queries via existing modules.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable
from datetime import datetime, timezone

from karen.ai.models import AIResult
from karen.ai.orchestrator import AIOrchestrator
from karen.ai.provider import AIProvider
from karen.config import KarenConfig, load_config
from karen.governance.audit import AuditLogger
from karen.governance.permissions import PermissionDecision, PermissionPolicy
from karen.memory.conversations import Conversation, ConversationMemory, Message
from karen.memory.database import DatabaseManager
from karen.memory.migrations import CURRENT_SCHEMA_VERSION, MigrationError, migrate
from karen.memory.preferences import DEFAULT_PREFERENCES, PreferenceStore


MAX_AUTO_TITLE_CHARS = 60


def make_conversation_title(text: str) -> str:
    """Derive a short, single-line conversation title from the first user message (Day 7)."""
    from karen.ai.prompts import clean_text

    line = " ".join(clean_text(text).split())
    if not line:
        return f"Session {_utc_now_iso()[:19]}"
    if len(line) > MAX_AUTO_TITLE_CHARS:
        line = line[: MAX_AUTO_TITLE_CHARS - 3].rstrip() + "..."
    return line


@dataclass(frozen=True)
class ConversationSummary:
    """Lightweight listing entry for a stored conversation (Day 7)."""

    id: int
    title: str
    created_at: str
    updated_at: str
    message_count: int


class SessionError(RuntimeError):
    """Raised when an AssistantSession operation cannot be completed safely.

    Day 6: when an AI turn fails, ``result`` carries the structured
    :class:`~karen.ai.models.AIResult` (error kind, provider, model).
    """

    def __init__(self, message: str, *, result: AIResult | None = None) -> None:
        super().__init__(message)
        self.result = result


# ---------------------------------------------------------------------------
# Structured response context (returned to callers instead of raw strings)
# ---------------------------------------------------------------------------

@dataclass
class ResponseContext:
    """Structured result returned after processing a user message.

    Attributes:
        conversation_id:  ID of the active conversation.
        user_message_id:  Message ID of the saved user turn.
        ai_response:      Placeholder – will carry the LLM reply once
                          the AI router is integrated.
        history:          Recent messages loaded for context.
        preferences:      Snapshot of relevant user preferences.
        permission_decision: Decision for the primary action evaluated.
        audit_event_ids:  IDs of audit events recorded this turn.
        schema_version:   Active database schema version.
        warnings:         Non-fatal issues encountered during processing.
        ai_result:        Day 6 structured AI result (None without a provider).
    """

    conversation_id: int
    user_message_id: int
    ai_response: str = "[AI response not yet implemented — Day 4-5]"
    history: list[Message] = field(default_factory=list)
    preferences: dict[str, str] = field(default_factory=dict)
    permission_decision: str = PermissionDecision.PENDING_CONFIRMATION
    audit_event_ids: list[int] = field(default_factory=list)
    schema_version: int = CURRENT_SCHEMA_VERSION
    warnings: list[str] = field(default_factory=list)
    ai_result: AIResult | None = None


# ---------------------------------------------------------------------------
# AssistantSession
# ---------------------------------------------------------------------------

class AssistantSession:
    """Central coordinator that wires together KAREN's Day 1-3 subsystems.

    Lifecycle::

        session = AssistantSession.create(config)
        ctx = session.process_message("Hello KAREN", conversation_id=None)
        session.close()

    Or as a context manager::

        with AssistantSession.create(config) as session:
            ctx = session.process_message("Hello KAREN")
    """

    # Day 3 default; Day 6 reads the limit from config.conversation.
    _HISTORY_LIMIT = 20

    def __init__(
        self,
        config: KarenConfig,
        db: DatabaseManager,
        memory: ConversationMemory,
        preferences: PreferenceStore,
        audit: AuditLogger,
        policy: PermissionPolicy,
        *,
        ai: AIProvider | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._ai = ai
        self._config = config
        self._db = db
        self._memory = memory
        self._preferences = preferences
        self._audit = audit
        self._policy = policy
        self._logger = logger or logging.getLogger("karen.session")
        self._active_conversation: Conversation | None = None
        self._orchestrator: AIOrchestrator | None = (
            AIOrchestrator(config, ai, memory) if ai is not None else None
        )

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def create(
        cls,
        config: KarenConfig | None = None,
        *,
        db: DatabaseManager | None = None,
        ai: AIProvider | None = None,
        logger: logging.Logger | None = None,
    ) -> AssistantSession:
        """Build and initialize a fully wired AssistantSession.

        Args:
            config: KarenConfig to use; loads from environment when None.
            db:     Pre-built DatabaseManager; constructed from config when None.
            logger: Optional logger override.

        Returns:
            Initialized AssistantSession with schema migrations applied and
            default preferences seeded.

        Raises:
            SessionError: When schema migration or initialization fails.
        """
        cfg = config or load_config()
        _db = db or DatabaseManager.from_config(cfg)

        # Apply forward migrations (also initializes schema if fresh).
        try:
            migrate(_db)
        except MigrationError as exc:
            raise SessionError(f"Database migration failed: {exc}") from exc

        memory = ConversationMemory(_db)
        prefs = PreferenceStore(_db)
        _logger = logger or logging.getLogger("karen.session")

        audit = AuditLogger(_db, logger=logging.getLogger("karen.governance"))
        policy = PermissionPolicy(audit)

        # Seed missing default preferences (never overwrites existing values).
        prefs.seed_defaults()

        # Record session start in audit trail (no message content).
        audit.record_event(
            "system",
            "session_start",
            PermissionDecision.ALLOWED,
            actor="system",
            reason="AssistantSession initialized successfully.",
        )

        return cls(
            cfg, _db, memory, prefs, audit, policy, ai=ai, logger=_logger
        )

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def config(self) -> KarenConfig:
        return self._config

    @property
    def db(self) -> DatabaseManager:
        return self._db

    @property
    def memory(self) -> ConversationMemory:
        return self._memory

    @property
    def preferences(self) -> PreferenceStore:
        return self._preferences

    @property
    def audit(self) -> AuditLogger:
        return self._audit

    @property
    def policy(self) -> PermissionPolicy:
        return self._policy

    @property
    def ai(self) -> AIProvider | None:
        return self._ai

    @property
    def active_conversation(self) -> Conversation | None:
        return self._active_conversation

    @property
    def orchestrator(self) -> AIOrchestrator | None:
        return self._orchestrator

    @property
    def productivity(self):
        """Governed tasks/reminders/briefing service (final sprint)."""
        if getattr(self, "_productivity", None) is None:
            from karen.productivity import ProductivityService
            self._productivity = ProductivityService(self._db, self._policy)
        return self._productivity

    @property
    def history_limit(self) -> int:
        return self._config.conversation.max_history_messages

    # ------------------------------------------------------------------
    # Core workflow: process_message
    # ------------------------------------------------------------------

    def process_message(
        self,
        user_input: str,
        *,
        conversation_id: int | None = None,
        conversation_title: str | None = None,
        on_token: Callable[[str], None] | None = None,
    ) -> ResponseContext:
        """Process a user message through the full Day 3 coordination workflow.

        Steps
        -----
        1. Validate input.
        2. Create or retrieve the conversation session.
        3. Save the user message.
        4. Load recent conversation history.
        5. Retrieve active user preferences.
        6. Evaluate permission for the primary memory action.
        7. Record relevant audit events (no message content in audit trail).
        8. Return a structured ResponseContext.

        Args:
            user_input:          The user's raw text input.
            conversation_id:     Existing conversation to continue; a new one
                                 is created when None.
            conversation_title:  Title used when creating a new conversation
                                 (Day 7: derived from the message when None).
            on_token:            Day 7 - stream the AI reply chunk by chunk to
                                 this callback (AI provider required).

        Returns:
            ResponseContext with context assembled for future AI integration.
        """
        # --- Step 1: validate input ---
        if not isinstance(user_input, str) or not user_input.strip():
            raise SessionError("user_input must be a non-empty string")

        warnings: list[str] = []
        audit_event_ids: list[int] = []

        # --- Step 2: create or retrieve conversation ---
        if conversation_id is not None:
            convo = self._memory.get_conversation(conversation_id)
            if convo is None:
                raise SessionError(
                    f"Conversation {conversation_id} does not exist"
                )
        else:
            title = conversation_title or make_conversation_title(user_input)
            convo = self._memory.create_conversation(title)
            # Audit: conversation created.
            e = self._audit.record_event(
                "memory",
                "create_conversation",
                PermissionDecision.ALLOWED,
                actor="assistant",
                target=f"conversation:{convo.id}",
            )
            audit_event_ids.append(e.id)

        self._active_conversation = convo

        # --- AI path (Day 5): generate first, persist only on success ---
        if self._ai is not None:
            return self._process_with_ai(
                user_input.strip(), convo, new_conversation=conversation_id is None,
                warnings=warnings, audit_event_ids=audit_event_ids, on_token=on_token,
            )

        # --- Step 3: save user message ---
        perm_save = self._policy.evaluate(
            "memory",
            "save_message",
            actor="user",
            target=f"conversation:{convo.id}",
        )
        audit_event_ids.append(perm_save.audit_event.id)

        if perm_save.decision != PermissionDecision.ALLOWED:
            raise SessionError(
                f"Permission denied for save_message: {perm_save.reason}"
            )

        user_msg = self._memory.save_message(convo.id, "user", user_input.strip())

        # --- Step 4: load recent conversation history ---
        perm_read = self._policy.evaluate(
            "memory",
            "read",
            actor="assistant",
            target=f"conversation:{convo.id}",
        )
        audit_event_ids.append(perm_read.audit_event.id)

        history: list[Message] = []
        if perm_read.decision == PermissionDecision.ALLOWED:
            history = self._memory.get_conversation_history(
                convo.id, limit=self.history_limit
            )
        else:
            warnings.append("History retrieval skipped: permission denied.")

        # --- Step 5: retrieve active user preferences ---
        prefs_snapshot = self._preferences.all()

        # --- Step 6: evaluate primary action permission ---
        # The primary action for a text message is memory read; already done above.
        primary_decision = perm_read.decision

        # --- Step 7: additional audit entry summarising the turn ---
        e_turn = self._audit.record_event(
            "memory",
            "process_turn",
            PermissionDecision.ALLOWED,
            actor="assistant",
            target=f"conversation:{convo.id}",
            reason=f"Processed user turn; history_len={len(history)}",
        )
        audit_event_ids.append(e_turn.id)

        # --- Step 8: return structured response context ---
        from karen.memory.migrations import get_schema_version
        schema_v = get_schema_version(self._db)

        return ResponseContext(
            conversation_id=convo.id,
            user_message_id=user_msg.id,
            history=history,
            preferences=prefs_snapshot,
            permission_decision=primary_decision,
            audit_event_ids=audit_event_ids,
            schema_version=schema_v,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # AI-backed turn (Day 5)
    # ------------------------------------------------------------------

    def _process_with_ai(
        self,
        text: str,
        convo: Conversation,
        *,
        new_conversation: bool,
        warnings: list[str],
        audit_event_ids: list[int],
        on_token: Callable[[str], None] | None = None,
    ) -> ResponseContext:
        """Run one governed turn through the Day 6 AIOrchestrator.

        Governance (permissions + audit) happens here; the orchestrator handles
        context, prompting, generation and atomic persistence. Nothing is saved
        unless the reply was generated AND both messages were stored together.
        A conversation created solely for a failed turn is removed again.
        """
        assert self._orchestrator is not None
        target = f"conversation:{convo.id}"

        perm_save = self._policy.evaluate("memory", "save_message", actor="user", target=target)
        audit_event_ids.append(perm_save.audit_event.id)
        perm_read = self._policy.evaluate("memory", "read", actor="assistant", target=target)
        audit_event_ids.append(perm_read.audit_event.id)
        perm_ai = self._policy.evaluate("ai", "generate", actor="assistant", target=target)
        audit_event_ids.append(perm_ai.audit_event.id)
        if perm_save.decision != PermissionDecision.ALLOWED:
            self._discard_if_new(convo, new_conversation)
            raise SessionError(f"Permission denied for save_message: {perm_save.reason}")
        if perm_ai.decision != PermissionDecision.ALLOWED:
            self._discard_if_new(convo, new_conversation)
            raise SessionError(f"Permission denied for ai.generate: {perm_ai.reason}")

        include_history = perm_read.decision == PermissionDecision.ALLOWED
        if not include_history:
            warnings.append("History retrieval skipped: permission denied.")

        result = self._orchestrator.run_turn(
            convo.id, text, include_history=include_history, on_token=on_token
        )

        if not result.success:
            self._discard_if_new(convo, new_conversation)
            self._audit.record_event(
                "system", "ai_generate", PermissionDecision.DENIED,
                actor="assistant", target=target,
                reason=f"AI turn failed: {result.error_kind} ({result.provider}/{result.model})",
            )
            raise SessionError(f"AI generation failed: {result.error_message}", result=result)

        if result.context_truncated:
            warnings.append("Older conversation history was left out to respect context limits.")
        if result.response_truncated:
            warnings.append("The model reply was truncated to the configured maximum length.")

        history = self._memory.get_conversation_history(convo.id, limit=self.history_limit)
        e = self._audit.record_event(
            "memory", "process_turn", PermissionDecision.ALLOWED,
            actor="assistant", target=target,
            reason=(
                f"AI turn via {result.provider}/{result.model}; "
                f"context_messages={result.context_messages}; history_len={len(history)}"
            ),
        )
        audit_event_ids.append(e.id)
        from karen.memory.migrations import get_schema_version
        return ResponseContext(
            conversation_id=convo.id,
            user_message_id=result.user_message_id or 0,
            ai_response=result.text,
            history=history,
            preferences=self._preferences.all(),
            permission_decision=perm_read.decision,
            audit_event_ids=audit_event_ids,
            schema_version=get_schema_version(self._db),
            warnings=warnings,
            ai_result=result,
        )

    def _discard_if_new(self, convo: Conversation, new_conversation: bool) -> None:
        """Remove an empty conversation created for a turn that failed."""
        if new_conversation:
            try:
                self._memory.delete_conversation(convo.id)
                self._active_conversation = None
            except Exception:  # noqa: BLE001
                self._logger.warning("Could not clean up conversation %s", convo.id)

    # ------------------------------------------------------------------
    # Conversation management (Day 7) - every action is permission-checked
    # and audited; audit records carry ids only, never titles or content.
    # ------------------------------------------------------------------

    def _require(self, action: str, target: str) -> None:
        check = self._policy.evaluate("memory", action, actor="user", target=target)
        if check.decision != PermissionDecision.ALLOWED:
            raise SessionError(f"Permission {check.decision} for memory.{action}: {check.reason}")

    def _existing(self, conversation_id: int) -> Conversation:
        try:
            convo = self._memory.get_conversation(conversation_id)
        except ValueError as exc:
            raise SessionError(str(exc)) from exc
        if convo is None:
            raise SessionError(f"Conversation {conversation_id} does not exist")
        return convo

    def list_conversations(self, limit: int = 10) -> list[ConversationSummary]:
        """Return the most recently active conversations with message counts."""
        self._require("read", "conversations")
        try:
            convos = self._memory.get_recent_conversations(limit=limit)
        except ValueError as exc:
            raise SessionError(str(exc)) from exc
        return [
            ConversationSummary(c.id, c.title, c.created_at, c.updated_at,
                                self._memory.count_messages(c.id))
            for c in convos
        ]

    def open_conversation(self, conversation_id: int) -> list[Message]:
        """Make an existing conversation active and return its recent history."""
        convo = self._existing(conversation_id)
        self._require("read", f"conversation:{convo.id}")
        self._active_conversation = convo
        return self._memory.get_conversation_history(convo.id, limit=self.history_limit)

    def rename_conversation(self, conversation_id: int, title: str) -> Conversation:
        """Rename a conversation (title is cleaned and length-limited)."""
        self._existing(conversation_id)
        self._require("rename_conversation", f"conversation:{conversation_id}")
        from karen.ai.prompts import clean_text
        cleaned = " ".join(clean_text(title if isinstance(title, str) else "").split())
        if not cleaned:
            raise SessionError("Conversation title must not be empty")
        if len(cleaned) > 200:
            raise SessionError("Conversation title must be at most 200 characters")
        convo = self._memory.rename_conversation(conversation_id, cleaned)
        if self._active_conversation and self._active_conversation.id == convo.id:
            self._active_conversation = convo
        return convo

    def delete_conversation(self, conversation_id: int, *, confirmed: bool = False) -> bool:
        """Permanently delete one conversation and its messages.

        ``confirmed=True`` is required: callers must obtain explicit user
        confirmation first. Unconfirmed requests are audited and refused.
        """
        target = f"conversation:{conversation_id}"
        self._existing(conversation_id)
        if not confirmed:
            self._audit.record_event(
                "memory", "delete_conversation", PermissionDecision.PENDING_CONFIRMATION,
                actor="user", target=target, reason="Deletion requested without confirmation.",
            )
            raise SessionError("Deleting a conversation requires explicit confirmation")
        self._require("delete_conversation", target)
        removed = self._memory.delete_conversation(conversation_id)
        if self._active_conversation and self._active_conversation.id == conversation_id:
            self._active_conversation = None
        return removed

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    def get_preference(self, key: str, *, default: str | None = None) -> str | None:
        """Retrieve a single user preference value."""
        return self._preferences.get(key, default=default)

    def set_preference(self, key: str, value: str) -> None:
        """Persist a single user preference and audit the config change."""
        self._preferences.set(key, value)
        self._audit.record_event(
            "config",
            "set_preference",
            PermissionDecision.ALLOWED,
            actor="user",
            target=f"preference:{key}",
            reason="User updated a preference.",
        )

    # ------------------------------------------------------------------
    # Context manager support
    # ------------------------------------------------------------------

    def close(self) -> None:
        """Shut down the session and release database resources."""
        try:
            self._audit.record_event(
                "system",
                "session_end",
                PermissionDecision.ALLOWED,
                actor="system",
                reason="AssistantSession closed.",
            )
        except Exception:  # noqa: BLE001
            pass
        if self._ai is not None:
            self._ai.close()
        self._db.close()

    def __enter__(self) -> AssistantSession:
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
