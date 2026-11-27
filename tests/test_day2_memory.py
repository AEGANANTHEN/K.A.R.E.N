"""Day 2 unit tests for SQLite database foundation and conversation memory."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karen.config import DatabaseConfig, load_config  # noqa: E402
from karen.memory import (  # noqa: E402
    DEFAULT_CONVERSATION_TITLE,
    ConversationMemory,
    ConversationNotFoundError,
    DatabaseError,
    DatabaseManager,
    create_conversation,
    delete_conversation,
    get_conversation_history,
    get_recent_conversations,
    save_message,
)


class TestDay2DatabaseAndMemory(unittest.TestCase):
    """Verify SQLite DatabaseManager and ConversationMemory using temporary DBs."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp_dir.name)
        self.db_path = self.tmp_path / "data" / "test_karen.db"
        self.db = DatabaseManager(self.db_path)
        self.db.initialize()
        self.memory = ConversationMemory(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp_dir.cleanup()

    def test_database_initialization_and_table_creation(self) -> None:
        self.assertTrue(self.db_path.is_file())
        # Re-initializing an existing database must be safe and idempotent.
        self.db.initialize()

        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
            table_names = {row["name"] for row in rows}
            fk_status = conn.execute("PRAGMA foreign_keys").fetchone()[0]

        self.assertTrue({"conversations", "messages", "audit_events"}.issubset(table_names))
        self.assertEqual(fk_status, 1)

    def test_config_integration_uses_configurable_relative_path(self) -> None:
        cfg = load_config(
            env_file=self.tmp_path / ".env.missing",
            environ={"KAREN_DB_PATH": "custom_data/karen_custom.db"},
        )
        manager = DatabaseManager.from_config(cfg, base_dir=self.tmp_path)
        manager.initialize()
        try:
            expected = self.tmp_path / "custom_data" / "karen_custom.db"
            self.assertEqual(manager.db_path, expected)
            self.assertTrue(expected.is_file())
        finally:
            manager.close()

        db_cfg_manager = DatabaseManager.from_config(
            DatabaseConfig(path=Path("nested/db.sqlite")),
            base_dir=self.tmp_path,
        )
        self.assertEqual(db_cfg_manager.db_path, self.tmp_path / "nested" / "db.sqlite")

    def test_in_memory_database_session_lifecycle(self) -> None:
        with DatabaseManager(":memory:") as mem_db:
            convo = create_conversation(mem_db, "In-Memory Session")
            save_message(mem_db, convo.id, "user", "Hello KAREN")
            history = get_conversation_history(mem_db, convo.id)
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0].content, "Hello KAREN")

    def test_create_save_and_retrieve_messages_across_roles(self) -> None:
        convo = self.memory.create_conversation("Day 2 Architecture Check")
        self.assertGreater(convo.id, 0)
        self.assertEqual(convo.title, "Day 2 Architecture Check")
        self.assertTrue(convo.created_at)

        m1 = self.memory.save_message(convo.id, "system", "You are KAREN.")
        m2 = self.memory.save_message(convo.id, "user", "Summarize today's plan.")
        m3 = self.memory.save_message(convo.id, "assistant", "Day 2 focuses on memory.")

        self.assertEqual((m1.role, m2.role, m3.role), ("system", "user", "assistant"))
        self.assertTrue(all(m.created_at for m in (m1, m2, m3)))

        history = self.memory.get_conversation_history(convo.id)
        self.assertEqual([m.id for m in history], [m1.id, m2.id, m3.id])
        self.assertEqual([m.content for m in history], [m1.content, m2.content, m3.content])

        latest_two = self.memory.get_conversation_history(convo.id, limit=2)
        self.assertEqual([m.id for m in latest_two], [m2.id, m3.id])

    def test_recent_conversations_order_and_deletion_cascade(self) -> None:
        c1 = create_conversation(self.db)
        self.assertEqual(c1.title, DEFAULT_CONVERSATION_TITLE)
        c2 = create_conversation(self.db, "Second Thread")

        # Saving a message to c1 updates its updated_at so c1 becomes most recent.
        save_message(self.db, c1.id, "user", "Touching first thread")

        recent = get_recent_conversations(self.db, limit=10)
        self.assertEqual([c.id for c in recent], [c1.id, c2.id])

        deleted = delete_conversation(self.db, c1.id)
        self.assertTrue(deleted)
        self.assertFalse(delete_conversation(self.db, c1.id))
        self.assertIsNone(self.memory.get_conversation(c1.id))

        with self.db.session() as conn:
            remaining_msgs = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE conversation_id = ?",
                (c1.id,),
            ).fetchone()[0]
        self.assertEqual(remaining_msgs, 0)

    def test_invalid_input_handling(self) -> None:
        convo = self.memory.create_conversation("Validation Thread")

        with self.assertRaises(ValueError):
            self.memory.create_conversation("   ")
        with self.assertRaises(ValueError):
            self.memory.save_message(convo.id, "moderator", "Invalid role")
        with self.assertRaises(ValueError):
            self.memory.save_message(convo.id, "user", "   ")
        with self.assertRaises(ValueError):
            self.memory.save_message(0, "user", "Bad id")
        with self.assertRaises(ValueError):
            self.memory.get_conversation_history(-1)
        with self.assertRaises(ValueError):
            self.memory.get_conversation_history(convo.id, limit=0)
        with self.assertRaises(ValueError):
            self.memory.get_recent_conversations(limit=0)
        with self.assertRaises(ValueError):
            self.memory.delete_conversation(0)

        with self.assertRaises(ConversationNotFoundError):
            self.memory.save_message(999999, "user", "Orphan message")
        with self.assertRaises(ConversationNotFoundError):
            self.memory.get_conversation_history(999999)

    def test_database_error_handling_and_rollback(self) -> None:
        with self.assertRaises(DatabaseError):
            DatabaseManager("")

        dir_manager = DatabaseManager(self.tmp_path)
        with self.assertRaises(DatabaseError):
            dir_manager.initialize()

        blocking_file = self.tmp_path / "not_a_directory"
        blocking_file.write_text("occupied", encoding="utf-8")
        bad_parent_manager = DatabaseManager(blocking_file / "karen.db")
        with self.assertRaises(DatabaseError):
            bad_parent_manager.initialize()

        # Verify failed SQL rolls back and raises DatabaseError.
        convo = self.memory.create_conversation("Rollback Thread")
        with self.assertRaises(DatabaseError):
            with self.db.session() as conn:
                conn.execute(
                    "INSERT INTO conversations (title, created_at, updated_at) VALUES (?, ?, ?)",
                    ("Uncommitted", "2026-01-01", "2026-01-01"),
                )
                conn.execute("SELECT * FROM nonexistent_table")

        titles = [c.title for c in self.memory.get_recent_conversations()]
        self.assertEqual(titles, [convo.title])

        # Verify direct SQLite constraint errors also wrap cleanly into DatabaseError.
        with self.assertRaises(DatabaseError):
            with self.db.session() as conn:
                conn.execute(
                    "INSERT INTO messages (conversation_id, role, content, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (convo.id, "invalid_role", "x", "2026-01-01"),
                )
        self.assertTrue(issubclass(DatabaseError, RuntimeError))
        self.assertIsNot(DatabaseError, sqlite3.Error)


if __name__ == "__main__":
    unittest.main()
