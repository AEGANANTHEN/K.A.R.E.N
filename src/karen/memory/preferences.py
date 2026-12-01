"""Persistent key-value user preferences backed by KAREN's SQLite database.

Preferences are stored in the `user_preferences` table created by Day 3
migration V2.  All reads and writes go through the existing DatabaseManager
session context so transactions and WAL journaling are inherited.

Note on voice/activation settings
-----------------------------------
Storing preferred_voice, wake_word, and activation_mode here records user
intent only.  Neither voice synthesis nor wake-word detection is operational
until the voice subsystem is implemented and tested.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping

from karen.memory.database import DatabaseManager

# Default preferences seeded on first assistant startup.
DEFAULT_PREFERENCES: dict[str, str] = {
    "assistant_name": "KAREN",
    "personality": "balanced",
    "preferred_voice": "female",    # preference only; TTS not yet implemented
    "activation_mode": "both",      # preference only; wake-word not yet implemented
    "wake_word": "Hey KAREN",       # preference only; detector not yet implemented
    "ai_mode": "auto",
}

_MAX_KEY_LENGTH = 64
_MAX_VALUE_LENGTH = 1024


class PreferenceError(ValueError):
    """Raised when a preference key or value fails validation."""


@dataclass(frozen=True, slots=True)
class Preference:
    """An immutable snapshot of a single persisted user preference."""

    key: str
    value: str
    updated_at: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_key(key: str) -> str:
    if not isinstance(key, str):
        raise PreferenceError("Preference key must be a string")
    cleaned = key.strip()
    if not cleaned:
        raise PreferenceError("Preference key must not be empty")
    if len(cleaned) > _MAX_KEY_LENGTH:
        raise PreferenceError(
            f"Preference key exceeds maximum length of {_MAX_KEY_LENGTH}: {cleaned!r}"
        )
    if not all(c.isalnum() or c in ("_", "-", ".") for c in cleaned):
        raise PreferenceError(
            f"Preference key contains invalid characters (use a-z, 0-9, _, -, .): {cleaned!r}"
        )
    return cleaned


def _validate_value(value: str) -> str:
    if not isinstance(value, str):
        raise PreferenceError("Preference value must be a string")
    if len(value) > _MAX_VALUE_LENGTH:
        raise PreferenceError(
            f"Preference value exceeds maximum length of {_MAX_VALUE_LENGTH}"
        )
    return value


def set_preference(db: DatabaseManager, key: str, value: str) -> Preference:
    """Insert or update a single preference.  Returns the saved Preference."""
    norm_key = _validate_key(key)
    norm_value = _validate_value(value)
    now = _utc_now_iso()
    db.ensure_initialized()

    with db.session() as conn:
        conn.execute(
            """
            INSERT INTO user_preferences (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value,
                                           updated_at = excluded.updated_at
            """,
            (norm_key, norm_value, now),
        )
    return Preference(key=norm_key, value=norm_value, updated_at=now)


def get_preference(
    db: DatabaseManager,
    key: str,
    *,
    default: str | None = None,
) -> str | None:
    """Return the preference value for *key*, or *default* if not found."""
    norm_key = _validate_key(key)
    db.ensure_initialized()

    with db.session() as conn:
        row = conn.execute(
            "SELECT value FROM user_preferences WHERE key = ?",
            (norm_key,),
        ).fetchone()
    return str(row["value"]) if row is not None else default


def get_preference_record(db: DatabaseManager, key: str) -> Preference | None:
    """Return the full Preference dataclass for *key*, or None."""
    norm_key = _validate_key(key)
    db.ensure_initialized()

    with db.session() as conn:
        row = conn.execute(
            "SELECT key, value, updated_at FROM user_preferences WHERE key = ?",
            (norm_key,),
        ).fetchone()
    if row is None:
        return None
    return Preference(
        key=str(row["key"]),
        value=str(row["value"]),
        updated_at=str(row["updated_at"]),
    )


def delete_preference(db: DatabaseManager, key: str) -> bool:
    """Delete a preference.  Returns True if a row was removed."""
    norm_key = _validate_key(key)
    db.ensure_initialized()

    with db.session() as conn:
        cursor = conn.execute(
            "DELETE FROM user_preferences WHERE key = ?",
            (norm_key,),
        )
    return cursor.rowcount > 0


def get_all_preferences(db: DatabaseManager) -> dict[str, str]:
    """Return all stored preferences as a plain key→value dict."""
    db.ensure_initialized()
    with db.session() as conn:
        rows = conn.execute(
            "SELECT key, value FROM user_preferences ORDER BY key ASC"
        ).fetchall()
    return {str(r["key"]): str(r["value"]) for r in rows}


def seed_defaults(
    db: DatabaseManager,
    defaults: Mapping[str, str] | None = None,
    *,
    overwrite: bool = False,
) -> int:
    """Write default preferences that are not yet stored.

    Args:
        db: Active DatabaseManager.
        defaults: Mapping of key → value defaults; uses DEFAULT_PREFERENCES
            when None.
        overwrite: When True, existing values are overwritten.

    Returns:
        Number of preferences written.
    """
    source = defaults if defaults is not None else DEFAULT_PREFERENCES
    written = 0
    for key, value in source.items():
        if overwrite:
            set_preference(db, key, value)
            written += 1
        else:
            existing = get_preference(db, key)
            if existing is None:
                set_preference(db, key, value)
                written += 1
    return written


class PreferenceStore:
    """High-level preference facade bound to a DatabaseManager."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    @property
    def db(self) -> DatabaseManager:
        return self._db

    def set(self, key: str, value: str) -> Preference:
        return set_preference(self._db, key, value)

    def get(self, key: str, *, default: str | None = None) -> str | None:
        return get_preference(self._db, key, default=default)

    def get_record(self, key: str) -> Preference | None:
        return get_preference_record(self._db, key)

    def delete(self, key: str) -> bool:
        return delete_preference(self._db, key)

    def all(self) -> dict[str, str]:
        return get_all_preferences(self._db)

    def seed_defaults(self, *, overwrite: bool = False) -> int:
        return seed_defaults(self._db, overwrite=overwrite)
