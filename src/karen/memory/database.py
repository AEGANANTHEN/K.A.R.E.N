"""SQLite database foundation and connection manager for KAREN."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from karen.config import DatabaseConfig, KarenConfig


class DatabaseError(RuntimeError):
    """Raised when a SQLite database initialization or query operation fails."""


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    category TEXT NOT NULL,
    action TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('allowed', 'denied', 'pending_confirmation')),
    actor TEXT NOT NULL DEFAULT 'system',
    target TEXT,
    reason TEXT
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation_id_id
    ON messages (conversation_id, id);

CREATE INDEX IF NOT EXISTS idx_conversations_updated_at
    ON conversations (updated_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_audit_events_timestamp
    ON audit_events (timestamp DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_audit_events_category_decision
    ON audit_events (category, decision);
"""


def _resolve_db_path(db_path: Path | str, base_dir: Path | None) -> Path | str:
    """Resolve and validate a SQLite database target without hardcoded absolute paths."""
    raw = str(db_path).strip()
    if not raw or raw == ".":
        raise DatabaseError("Database path must not be empty.")
    if raw == ":memory:":
        return ":memory:"

    candidate = Path(raw)
    if not candidate.is_absolute() and base_dir is not None:
        candidate = base_dir / candidate
    return candidate


class DatabaseManager:
    """Centralized SQLite connection and schema manager for KAREN."""

    def __init__(
        self,
        db_path: Path | str = Path("data/karen.db"),
        *,
        base_dir: Path | None = None,
        timeout: float = 30.0,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self._target = _resolve_db_path(db_path, base_dir)
        self._timeout = timeout
        self._memory_conn: sqlite3.Connection | None = None
        self._initialized = False

    @classmethod
    def from_config(
        cls,
        config: KarenConfig | DatabaseConfig,
        *,
        base_dir: Path | None = None,
        timeout: float = 30.0,
    ) -> DatabaseManager:
        """Create a DatabaseManager from KarenConfig or DatabaseConfig."""
        db_cfg = getattr(config, "database", config)
        return cls(db_cfg.path, base_dir=base_dir, timeout=timeout)

    @property
    def db_path(self) -> Path | str:
        """Return the configured SQLite path or ':memory:'."""
        return self._target

    @property
    def is_memory(self) -> bool:
        """Return True when backed by an in-memory SQLite database."""
        return self._target == ":memory:"

    def _open_connection(self) -> sqlite3.Connection:
        """Open a configured SQLite connection."""
        if not self.is_memory:
            assert isinstance(self._target, Path)
            if self._target.exists() and self._target.is_dir():
                raise DatabaseError(f"Database path points to a directory: {self._target}")
            try:
                self._target.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise DatabaseError(
                    f"Failed to prepare database directory {self._target.parent}: {exc}"
                ) from exc

        try:
            conn = sqlite3.connect(
                str(self._target),
                timeout=self._timeout,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            if not self.is_memory:
                conn.execute("PRAGMA journal_mode = WAL;")
            return conn
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to connect to SQLite database {self._target}: {exc}") from exc

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        """Yield a transactional SQLite connection with automatic commit/rollback/cleanup."""
        if self.is_memory:
            if self._memory_conn is None:
                self._memory_conn = self._open_connection()
            conn = self._memory_conn
        else:
            conn = self._open_connection()

        try:
            yield conn
            conn.commit()
        except DatabaseError:
            conn.rollback()
            raise
        except sqlite3.Error as exc:
            conn.rollback()
            raise DatabaseError(f"SQLite operation failed: {exc}") from exc
        except Exception:
            conn.rollback()
            raise
        finally:
            if not self.is_memory:
                conn.close()

    def initialize(self) -> None:
        """Create required database directories and tables if they do not exist."""
        with self.session() as conn:
            conn.executescript(SCHEMA_SQL)
        self._initialized = True

    def ensure_initialized(self) -> None:
        """Initialize the schema once per manager lifecycle."""
        if not self._initialized:
            self.initialize()

    def close(self) -> None:
        """Release any held database connection (primarily for ':memory:' mode)."""
        if self._memory_conn is not None:
            try:
                self._memory_conn.close()
            finally:
                self._memory_conn = None
                self._initialized = False

    def __enter__(self) -> DatabaseManager:
        self.initialize()
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()
