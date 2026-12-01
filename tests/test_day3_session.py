"""Day 3 unit tests for the AssistantSession coordinator."""

from __future__ import annotations

import logging
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karen.config import KarenConfig, load_config  # noqa: E402
from karen.governance.permissions import PermissionDecision  # noqa: E402
from karen.memory import DatabaseManager, migrate  # noqa: E402
from karen.session import AssistantSession, ResponseContext, SessionError  # noqa: E402


def _make_session(tmp_root: Path) -> AssistantSession:
    """Build an isolated AssistantSession backed by a temp file database."""
    cfg = load_config(env_file=tmp_root / ".env.missing", environ={})
    db = DatabaseManager(tmp_root / "data" / "session_test.db")
    quiet = logging.getLogger("karen.test.session")
    quiet.addHandler(logging.NullHandler())
    quiet.propagate = False
    return AssistantSession.create(config=cfg, db=db, logger=quiet)


class TestDay3AssistantSession(unittest.TestCase):
    """Verify AssistantSession initialization, coordination, and integration."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # --- initialization ---

    def test_session_creates_and_closes_cleanly(self) -> None:
        session = _make_session(self.root)
        self.assertIsNotNone(session.config)
        self.assertIsNotNone(session.db)
        self.assertIsNotNone(session.memory)
        self.assertIsNotNone(session.preferences)
        self.assertIsNotNone(session.audit)
        self.assertIsNotNone(session.policy)
        session.close()

    def test_session_as_context_manager(self) -> None:
        with _make_session(self.root) as session:
            self.assertIsNotNone(session.config)

    def test_session_seeds_default_preferences_on_start(self) -> None:
        with _make_session(self.root) as session:
            prefs = session.preferences.all()
            self.assertIn("personality", prefs)
            self.assertIn("preferred_voice", prefs)
            self.assertIn("wake_word", prefs)
            self.assertIn("ai_mode", prefs)
            self.assertEqual(prefs["personality"], "balanced")
            self.assertEqual(prefs["preferred_voice"], "female")
            self.assertEqual(prefs["wake_word"], "Hey KAREN")

    def test_schema_migrated_to_current_version(self) -> None:
        from karen.memory import CURRENT_SCHEMA_VERSION, get_schema_version
        with _make_session(self.root) as session:
            v = get_schema_version(session.db)
            self.assertEqual(v, CURRENT_SCHEMA_VERSION)

    # --- process_message workflow ---

    def test_process_message_returns_response_context(self) -> None:
        with _make_session(self.root) as session:
            ctx = session.process_message("Hello KAREN")
            self.assertIsInstance(ctx, ResponseContext)
            self.assertGreater(ctx.conversation_id, 0)
            self.assertGreater(ctx.user_message_id, 0)
            self.assertIn("[AI response not yet implemented", ctx.ai_response)

    def test_process_message_persists_user_message(self) -> None:
        with _make_session(self.root) as session:
            ctx = session.process_message("Test persistence")
            history = session.memory.get_conversation_history(ctx.conversation_id)
            user_msgs = [m for m in history if m.role == "user"]
            self.assertTrue(any(m.id == ctx.user_message_id for m in user_msgs))
            self.assertTrue(
                any(m.content == "Test persistence" for m in user_msgs)
            )

    def test_process_message_loads_history(self) -> None:
        with _make_session(self.root) as session:
            ctx1 = session.process_message("First message")
            ctx2 = session.process_message(
                "Second message", conversation_id=ctx1.conversation_id
            )
            self.assertGreater(len(ctx2.history), 0)

    def test_process_message_includes_preferences_snapshot(self) -> None:
        with _make_session(self.root) as session:
            ctx = session.process_message("Preference check")
            self.assertIn("personality", ctx.preferences)
            self.assertEqual(ctx.preferences["personality"], "balanced")

    def test_process_message_records_audit_events(self) -> None:
        with _make_session(self.root) as session:
            ctx = session.process_message("Audit check")
            self.assertGreater(len(ctx.audit_event_ids), 0)
            events = session.audit.get_recent_events(limit=20)
            recorded_ids = {e.id for e in events}
            for eid in ctx.audit_event_ids:
                self.assertIn(eid, recorded_ids)

    def test_process_message_permission_decision_allowed(self) -> None:
        with _make_session(self.root) as session:
            ctx = session.process_message("Permission test")
            self.assertEqual(ctx.permission_decision, PermissionDecision.ALLOWED)

    def test_process_message_continues_existing_conversation(self) -> None:
        with _make_session(self.root) as session:
            ctx1 = session.process_message("Turn 1")
            ctx2 = session.process_message(
                "Turn 2", conversation_id=ctx1.conversation_id
            )
            self.assertEqual(ctx1.conversation_id, ctx2.conversation_id)
            history = session.memory.get_conversation_history(ctx1.conversation_id)
            self.assertEqual(len([m for m in history if m.role == "user"]), 2)

    def test_process_message_raises_for_invalid_conversation_id(self) -> None:
        with _make_session(self.root) as session:
            with self.assertRaises(SessionError):
                session.process_message("Orphan", conversation_id=999999)

    # --- input validation ---

    def test_process_message_raises_for_empty_input(self) -> None:
        with _make_session(self.root) as session:
            with self.assertRaises(SessionError):
                session.process_message("")
            with self.assertRaises(SessionError):
                session.process_message("   ")

    # --- preference helpers on session ---

    def test_set_and_get_preference_via_session(self) -> None:
        with _make_session(self.root) as session:
            session.set_preference("ai_mode", "local")
            self.assertEqual(session.get_preference("ai_mode"), "local")

    def test_get_preference_returns_default(self) -> None:
        with _make_session(self.root) as session:
            val = session.get_preference("nonexistent_key", default="fallback")
            self.assertEqual(val, "fallback")

    # --- cross-session persistence ---

    def test_session_data_persists_after_restart(self) -> None:
        cfg = load_config(env_file=self.root / ".env.missing", environ={})
        db_path = self.root / "data" / "persist.db"

        # First session
        with AssistantSession.create(
            config=cfg, db=DatabaseManager(db_path)
        ) as s1:
            ctx = s1.process_message("Survive restart")
            convo_id = ctx.conversation_id
            s1.set_preference("personality", "concise")

        # Second session on the same database file
        with AssistantSession.create(
            config=cfg, db=DatabaseManager(db_path)
        ) as s2:
            history = s2.memory.get_conversation_history(convo_id)
            user_msgs = [m for m in history if m.role == "user"]
            self.assertTrue(
                any(m.content == "Survive restart" for m in user_msgs)
            )
            self.assertEqual(s2.get_preference("personality"), "concise")

    # --- schema version in context ---

    def test_response_context_schema_version(self) -> None:
        from karen.memory import CURRENT_SCHEMA_VERSION
        with _make_session(self.root) as session:
            ctx = session.process_message("Schema version check")
            self.assertEqual(ctx.schema_version, CURRENT_SCHEMA_VERSION)


if __name__ == "__main__":
    unittest.main()
