"""Database schema versioning and forward-migration engine for KAREN.

Design decisions
----------------
- A `schema_migrations` table records which schema version has been applied.
- The Day 2 baseline schema (conversations, messages, audit_events) is
  treated as version 1.  Databases that already contain those tables but
  no `schema_migrations` table are auto-stamped at version 1 on first run.
- Each migration is a plain SQL string executed inside a single transaction.
  If the transaction fails the whole migration is rolled back and a
  MigrationError is raised; the database is left at the previous version.
- Migrations are applied one at a time in version order so skipping
  versions is not supported.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from karen.memory.database import DatabaseError, DatabaseManager

CURRENT_SCHEMA_VERSION = 2


class MigrationError(DatabaseError):
    """Raised when a database migration cannot be applied safely."""


# ---------------------------------------------------------------------------
# Individual migration SQL blocks.
# V1 is the Day 2 baseline; it is used only to stamp pre-existing databases.
# ---------------------------------------------------------------------------

_MIGRATION_V1_STAMP = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
"""

# V2 adds the user_preferences table (Day 3).
_MIGRATION_V2 = """
CREATE TABLE IF NOT EXISTS user_preferences (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_preferences_key ON user_preferences (key);
"""

# Ordered list of (version, sql).  Version 1 is a special stamp-only step.
_MIGRATIONS: list[tuple[int, str]] = [
    (1, _MIGRATION_V1_STAMP),
    (2, _MIGRATION_V2),
]


@dataclass(frozen=True, slots=True)
class MigrationRecord:
    """Represents a single applied schema migration."""

    version: int
    applied_at: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tables_exist(db: DatabaseManager, *table_names: str) -> bool:
    """Return True when every named table is present in sqlite_master."""
    with db.session() as conn:
        existing = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    return all(t in existing for t in table_names)


def get_schema_version(db: DatabaseManager) -> int:
    """Return the current schema version recorded in schema_migrations.

    Returns 0 when the table does not exist yet (fresh database or
    pre-Day-3 database that has not been migrated).
    """
    if not _tables_exist(db, "schema_migrations"):
        return 0
    with db.session() as conn:
        row = conn.execute(
            "SELECT MAX(version) AS v FROM schema_migrations"
        ).fetchone()
    return int(row["v"]) if row and row["v"] is not None else 0


def _stamp_version(db: DatabaseManager, version: int, conn: object) -> None:
    """Record a migration version inside an already-open connection."""
    import sqlite3  # local import to avoid circular issues

    assert isinstance(conn, sqlite3.Connection)
    conn.execute(
        "INSERT OR REPLACE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
        (version, _utc_now_iso()),
    )


def _split_sql_statements(sql: str) -> list[str]:
    """Split a migration SQL block into executable non-comment statements."""
    lines = [
        line for line in sql.splitlines()
        if not line.lstrip().startswith("--")
    ]
    cleaned = "\n".join(lines)
    return [stmt.strip() for stmt in cleaned.split(";") if stmt.strip()]


def migrate(
    db: DatabaseManager,
    migrations: list[tuple[int, str]] | None = None,
) -> int:
    """Apply all pending forward migrations and return the new schema version.

    Safe to call on fresh databases (runs all migrations from scratch) and on
    databases that already have some migrations applied (skips those already
    recorded).  Idempotent when no pending migrations exist.
    """
    # Ensure the base tables exist (conversations / messages / audit_events)
    # before we try to stamp them as version 1.
    db.ensure_initialized()

    current = get_schema_version(db)
    plan = _MIGRATIONS if migrations is None else migrations

    for version, sql in plan:
        if version <= current:
            continue  # already applied

        try:
            with db.session() as conn:
                if not conn.in_transaction:
                    conn.execute("BEGIN")
                for statement in _split_sql_statements(sql):
                    conn.execute(statement)
                _stamp_version(db, version, conn)
        except Exception as exc:
            raise MigrationError(
                f"Migration to version {version} failed: {exc}"
            ) from exc

    return get_schema_version(db)


def get_migration_history(db: DatabaseManager) -> list[MigrationRecord]:
    """Return all recorded migration versions ordered ascending."""
    if not _tables_exist(db, "schema_migrations"):
        return []
    with db.session() as conn:
        rows = conn.execute(
            "SELECT version, applied_at FROM schema_migrations ORDER BY version ASC"
        ).fetchall()
    return [
        MigrationRecord(version=int(r["version"]), applied_at=str(r["applied_at"]))
        for r in rows
    ]
