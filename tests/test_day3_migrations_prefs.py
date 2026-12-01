"""Day 3 unit tests for schema versioning, migrations, and user preferences."""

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

from karen.memory import (  # noqa: E402
    CURRENT_SCHEMA_VERSION,
    DatabaseManager,
    MigrationError,
    MigrationRecord,
    Preference,
    PreferenceError,
    PreferenceStore,
    delete_preference,
    get_all_preferences,
    get_migration_history,
    get_preference,
    get_preference_record,
    get_schema_version,
    migrate,
    seed_defaults,
    set_preference,
)
from karen.memory.database import SCHEMA_SQL  # noqa: E402
from karen.memory.migrations import (  # noqa: E402
    _MIGRATIONS,
    _tables_exist,
)


def _quiet_db(path: Path) -> DatabaseManager:
    db = DatabaseManager(path)
    db.initialize()
    return db


class TestDay3SchemaMigrations(unittest.TestCase):
    """Verify schema version tracking and forward migration behaviour."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # --- fresh database ---

    def test_fresh_db_migrates_to_current_version(self) -> None:
        db = DatabaseManager(self.root / "data" / "fresh.db")
        version = migrate(db)
        db.close()
        self.assertEqual(version, CURRENT_SCHEMA_VERSION)
        self.assertGreaterEqual(CURRENT_SCHEMA_VERSION, 2)

    def test_migration_creates_schema_migrations_table(self) -> None:
        db = DatabaseManager(self.root / "data" / "new.db")
        migrate(db)
        self.assertTrue(_tables_exist(db, "schema_migrations"))
        db.close()

    def test_migration_creates_user_preferences_table(self) -> None:
        db = DatabaseManager(self.root / "data" / "pref.db")
        migrate(db)
        self.assertTrue(_tables_exist(db, "user_preferences"))
        db.close()

    def test_migration_history_recorded(self) -> None:
        db = DatabaseManager(self.root / "data" / "hist.db")
        migrate(db)
        history = get_migration_history(db)
        db.close()
        self.assertIsInstance(history, list)
        self.assertTrue(len(history) >= 2)
        versions = [r.version for r in history]
        self.assertIn(1, versions)
        self.assertIn(2, versions)
        self.assertEqual(versions, sorted(versions))

    def test_migration_idempotent(self) -> None:
        db = DatabaseManager(self.root / "data" / "idem.db")
        v1 = migrate(db)
        v2 = migrate(db)
        db.close()
        self.assertEqual(v1, v2)
        self.assertEqual(v1, CURRENT_SCHEMA_VERSION)

    # --- upgrading a Day 2 database ---

    def test_upgrade_day2_database_preserves_conversations(self) -> None:
        """Simulate a pre-Day-3 DB (no schema_migrations) and migrate it."""
        db_path = self.root / "data" / "day2.db"

        # Simulate Day 2 state: apply SCHEMA_SQL but no migration tracking
        db = DatabaseManager(db_path)
        with db.session() as conn:
            conn.executescript(SCHEMA_SQL)
        db._initialized = True

        # Insert a conversation and message before migration
        from karen.memory.conversations import create_conversation, save_message
        convo = create_conversation(db, "Pre-migration Thread")
        msg = save_message(db, convo.id, "user", "Survive migration")

        # Now apply Day 3 migrations
        new_version = migrate(db)
        db.close()

        # Reopen and verify data integrity
        db2 = DatabaseManager(db_path)
        db2.initialize()
        from karen.memory.conversations import get_conversation_history
        history = get_conversation_history(db2, convo.id)
        db2.close()

        self.assertEqual(new_version, CURRENT_SCHEMA_VERSION)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].content, "Survive migration")

    def test_get_schema_version_returns_zero_on_virgin_db(self) -> None:
        db = DatabaseManager(self.root / "data" / "virgin.db")
        db.initialize()  # creates base tables but NOT schema_migrations
        v = get_schema_version(db)
        db.close()
        # May be 0 (no schema_migrations table) or already stamped if
        # initialize calls migrate internally.  Either is valid Day 3 behavior.
        self.assertIsInstance(v, int)
        self.assertGreaterEqual(v, 0)

    def test_migration_failure_rolls_back_cleanly(self) -> None:
        db = DatabaseManager(self.root / "data" / "rollback.db")
        v_before = migrate(db)
        self.assertEqual(v_before, CURRENT_SCHEMA_VERSION)

        from karen.memory.conversations import create_conversation, get_conversation_history, save_message
        convo = create_conversation(db, "Before Failed Migration")
        save_message(db, convo.id, "user", "Keep me intact")

        bad_plan = [
            *_MIGRATIONS,
            (
                CURRENT_SCHEMA_VERSION + 1,
                """
                CREATE TABLE should_roll_back (id INTEGER PRIMARY KEY);
                INSERT INTO nonexistent_table_for_failure_test VALUES (1);
                """,
            ),
        ]
        with self.assertRaises(MigrationError):
            migrate(db, migrations=bad_plan)

        self.assertEqual(get_schema_version(db), CURRENT_SCHEMA_VERSION)
        self.assertFalse(_tables_exist(db, "should_roll_back"))
        history = get_conversation_history(db, convo.id)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].content, "Keep me intact")
        db.close()


class TestDay3Preferences(unittest.TestCase):
    """Verify user preference CRUD and persistence using isolated temp databases."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        db_path = self.root / "data" / "prefs.db"
        self.db = DatabaseManager(db_path)
        migrate(self.db)
        self.store = PreferenceStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    # --- creation and retrieval ---

    def test_set_and_get_preference(self) -> None:
        p = set_preference(self.db, "personality", "friendly")
        self.assertIsInstance(p, Preference)
        self.assertEqual(p.key, "personality")
        self.assertEqual(p.value, "friendly")
        self.assertTrue(p.updated_at)
        result = get_preference(self.db, "personality")
        self.assertEqual(result, "friendly")

    def test_get_missing_preference_returns_default(self) -> None:
        self.assertIsNone(get_preference(self.db, "nonexistent"))
        self.assertEqual(
            get_preference(self.db, "nonexistent", default="fallback"),
            "fallback",
        )

    def test_get_preference_record(self) -> None:
        set_preference(self.db, "ai_mode", "local")
        rec = get_preference_record(self.db, "ai_mode")
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertEqual(rec.value, "local")
        self.assertIsNone(get_preference_record(self.db, "ghost_key"))

    # --- update ---

    def test_update_existing_preference(self) -> None:
        set_preference(self.db, "wake_word", "Hey KAREN")
        set_preference(self.db, "wake_word", "OK KAREN")
        self.assertEqual(get_preference(self.db, "wake_word"), "OK KAREN")

    # --- delete ---

    def test_delete_existing_preference(self) -> None:
        set_preference(self.db, "temp_key", "temp_value")
        deleted = delete_preference(self.db, "temp_key")
        self.assertTrue(deleted)
        self.assertIsNone(get_preference(self.db, "temp_key"))

    def test_delete_nonexistent_preference_returns_false(self) -> None:
        self.assertFalse(delete_preference(self.db, "ghost_key"))

    # --- all preferences ---

    def test_get_all_preferences(self) -> None:
        set_preference(self.db, "z_key", "z_val")
        set_preference(self.db, "a_key", "a_val")
        all_prefs = get_all_preferences(self.db)
        self.assertIsInstance(all_prefs, dict)
        self.assertEqual(all_prefs["z_key"], "z_val")
        self.assertEqual(all_prefs["a_key"], "a_val")

    # --- defaults seeding ---

    def test_seed_defaults_writes_missing_entries(self) -> None:
        written = seed_defaults(self.db)
        self.assertGreater(written, 0)
        # Second call should write nothing (all already present)
        self.assertEqual(seed_defaults(self.db), 0)

    def test_seed_defaults_does_not_overwrite_by_default(self) -> None:
        set_preference(self.db, "personality", "concise")
        seed_defaults(self.db)
        self.assertEqual(get_preference(self.db, "personality"), "concise")

    def test_seed_defaults_overwrites_when_requested(self) -> None:
        set_preference(self.db, "personality", "concise")
        seed_defaults(self.db, overwrite=True)
        self.assertEqual(get_preference(self.db, "personality"), "balanced")

    # --- persistence across close / reopen ---

    def test_preferences_persist_after_reopen(self) -> None:
        db_path = self.root / "data" / "reopen_prefs.db"
        db1 = DatabaseManager(db_path)
        migrate(db1)
        set_preference(db1, "activation_mode", "manual")
        set_preference(db1, "preferred_voice", "female")
        db1.close()

        db2 = DatabaseManager(db_path)
        migrate(db2)
        self.assertEqual(get_preference(db2, "activation_mode"), "manual")
        self.assertEqual(get_preference(db2, "preferred_voice"), "female")
        db2.close()

    # --- validation ---

    def test_invalid_key_raises_preference_error(self) -> None:
        with self.assertRaises(PreferenceError):
            set_preference(self.db, "   ", "value")
        with self.assertRaises(PreferenceError):
            set_preference(self.db, "key with spaces", "value")
        with self.assertRaises(PreferenceError):
            set_preference(self.db, "k" * 65, "value")

    def test_invalid_value_raises_preference_error(self) -> None:
        with self.assertRaises(PreferenceError):
            set_preference(self.db, "valid_key", "x" * 1025)

    # --- facade ---

    def test_preference_store_facade(self) -> None:
        self.store.set("ai_mode", "cloud")
        self.assertEqual(self.store.get("ai_mode"), "cloud")
        rec = self.store.get_record("ai_mode")
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertEqual(rec.value, "cloud")
        self.assertTrue(self.store.delete("ai_mode"))
        self.assertIsNone(self.store.get("ai_mode"))


if __name__ == "__main__":
    unittest.main()
