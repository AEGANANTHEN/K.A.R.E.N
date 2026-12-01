"""Central assistant session coordinator for KAREN.

Integrates KarenConfig, DatabaseManager, ConversationMemory, PreferenceStore,
AuditLogger, and PermissionPolicy into a single lightweight session object.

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
from datetime import datetime, timezone

from karen.config import KarenConfig, load_config
from karen.governance.audit import AuditLogger
from karen.governance.permissions import PermissionDecision, PermissionPolicy
from karen.memory.conversations import Conversation, ConversationMemory, Message
from karen.memory.database import DatabaseManager
from karen.memory.migrations import CURRENT_SCHEMA_VERSION, MigrationError, migrate
from karen.memory.preferences import DEFAULT_PREFERENCES, PreferenceStore


class SessionError(RuntimeError):
    """Raised when an AssistantSession operation cannot be completed safely."""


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

    # Number of recent messages to load as context window.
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
        logger: logging.Logger | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._memory = memory
        self._preferences = preferences
        self._audit = audit
        self._policy = policy
        self._logger = logger or logging.getLogger("karen.session")
        self._active_conversation: Conversation | None = None

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def create(
        cls,
        config: KarenConfig | None = None,
        *,
        db: DatabaseManager | None = None,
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
            cfg, _db, memory, prefs, audit, policy, logger=_logger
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
    def active_conversation(self) -> Conversation | None:
        return self._active_conversation

    # ------------------------------------------------------------------
    # Core workflow: process_message
    # ------------------------------------------------------------------

    def process_message(
        self,
        user_input: str,
        *,
        conversation_id: int | None = None,
        conversation_title: str | None = None,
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
            conversation_title:  Title used when creating a new conversation.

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
            title = conversation_title or f"Session {_utc_now_iso()[:19]}"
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
                convo.id, limit=self._HISTORY_LIMIT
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
