"""Day 2 unit tests for governance permissions and audit logging."""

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

from karen.governance import (  # noqa: E402
    AuditLogger,
    PermissionDecision,
    PermissionPolicy,
    sanitize_audit_text,
)
from karen.memory import DatabaseManager  # noqa: E402


class TestDay2GovernanceAndAudit(unittest.TestCase):
    """Verify audit event persistence, redaction, and permission policy evaluation."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp_dir.name)
        self.db_path = self.tmp_path / "data" / "audit_test.db"
        self.db = DatabaseManager(self.db_path)
        self.db.initialize()
        quiet_logger = logging.getLogger("karen.test.governance")
        quiet_logger.handlers.clear()
        quiet_logger.addHandler(logging.NullHandler())
        quiet_logger.propagate = False
        self.audit = AuditLogger(self.db, logger=quiet_logger)
        self.policy = PermissionPolicy(self.audit)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp_dir.cleanup()

    def test_record_and_query_audit_events(self) -> None:
        e1 = self.audit.record_event(
            "memory",
            "create_conversation",
            PermissionDecision.ALLOWED,
            actor="user",
            target="conversation:1",
            reason="User created conversation.",
        )
        e2 = self.audit.record_event(
            "automation",
            "launch_app",
            PermissionDecision.PENDING_CONFIRMATION,
            actor="assistant",
            target="app:notepad",
            reason="Requires user confirmation.",
        )
        e3 = self.audit.record_event(
            "security",
            "export_secrets",
            PermissionDecision.DENIED,
            actor="assistant",
            target="env",
            reason="Blocked by policy.",
        )

        self.assertGreater(e3.id, e2.id)
        self.assertTrue(e1.timestamp and e2.timestamp and e3.timestamp)
        self.assertEqual(self.audit.count_events(), 3)
        self.assertEqual(self.audit.count_events(decision=PermissionDecision.DENIED), 1)

        recent = self.audit.get_recent_events(limit=10)
        self.assertEqual([e.id for e in recent], [e3.id, e2.id, e1.id])

        automation_events = self.audit.get_recent_events(category="automation")
        self.assertEqual(len(automation_events), 1)
        self.assertEqual(automation_events[0].action, "launch_app")

    def test_sensitive_data_is_redacted_in_audit_trail(self) -> None:
        raw_secret = (
            "Attempted call with api_key=supersecret123 password=MyPass99! "
            "Bearer abcdef123456 sk-proj-1234567890abcdef"
        )
        scrubbed = sanitize_audit_text(raw_secret)
        self.assertIsNotNone(scrubbed)
        assert scrubbed is not None
        self.assertNotIn("supersecret123", scrubbed)
        self.assertNotIn("MyPass99!", scrubbed)
        self.assertNotIn("abcdef123456", scrubbed)
        self.assertNotIn("sk-proj-1234567890abcdef", scrubbed)
        self.assertIn("[REDACTED]", scrubbed)

        event = self.audit.record_event(
            "ai",
            "configure_provider",
            PermissionDecision.DENIED,
            target="token=ghp_1234567890abcdef1234",
            reason="Rejected api_key=my_secret_value",
        )
        self.assertNotIn("ghp_1234567890abcdef1234", event.target or "")
        self.assertNotIn("my_secret_value", event.reason or "")

    def test_permission_policy_decisions_recorded_without_execution(self) -> None:
        allowed_res = self.policy.evaluate(
            "memory",
            "save_message",
            actor="assistant",
            target="conversation:1",
        )
        self.assertEqual(allowed_res.decision, PermissionDecision.ALLOWED)

        pending_res = self.policy.evaluate(
            "automation",
            "open_browser",
            actor="assistant",
            target="msedge.exe",
        )
        self.assertEqual(pending_res.decision, PermissionDecision.PENDING_CONFIRMATION)

        denied_res = self.policy.evaluate(
            "security",
            "export_secrets",
            actor="assistant",
            target=".env",
        )
        self.assertEqual(denied_res.decision, PermissionDecision.DENIED)

        unknown_res = self.policy.evaluate(
            "productivity",
            "unregistered_action",
            actor="assistant",
        )
        self.assertEqual(unknown_res.decision, PermissionDecision.PENDING_CONFIRMATION)

        self.assertEqual(self.audit.count_events(), 4)
        self.assertEqual(
            self.audit.count_events(decision=PermissionDecision.PENDING_CONFIRMATION),
            2,
        )

    def test_invalid_audit_and_policy_inputs(self) -> None:
        with self.assertRaises(ValueError):
            self.audit.record_event("unknown_category", "act", PermissionDecision.ALLOWED)
        with self.assertRaises(ValueError):
            self.audit.record_event("memory", "act", "maybe")
        with self.assertRaises(ValueError):
            self.audit.record_event("memory", "   ", PermissionDecision.ALLOWED)
        with self.assertRaises(ValueError):
            self.audit.record_event("memory", "act", PermissionDecision.ALLOWED, actor="")
        with self.assertRaises(ValueError):
            self.audit.get_recent_events(limit=0)
        with self.assertRaises(ValueError):
            self.policy.evaluate("automation", "   ")


if __name__ == "__main__":
    unittest.main()
