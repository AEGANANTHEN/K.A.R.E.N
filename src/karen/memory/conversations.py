"""Conversation persistence backed by KAREN's SQLite database."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from karen.memory.database import DatabaseManager

VALID_ROLES = ("system", "user", "assistant")
DEFAULT_CONVERSATION_TITLE = "New Conversation"


class ConversationNotFoundError(LookupError):
    """Raised when a requested conversation ID does not exist."""


@dataclass(frozen=True, slots=True)
class Conversation:
    """Represents a persisted conversation thread."""

    id: int
    title: str
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class Message:
    """Represents a persisted message within a conversation."""

    id: int
    conversation_id: int
    role: str
    content: str
    created_at: str


def _utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _validate_conversation_id(conversation_id: int) -> int:
    """Validate that a conversation ID is a positive integer."""
    if isinstance(conversation_id, bool) or not isinstance(conversation_id, int) or conversation_id <= 0:
        raise ValueError(f"conversation_id must be a positive integer, got {conversation_id!r}")
    return conversation_id


def _validate_limit(limit: int | None, field_name: str = "limit") -> int | None:
    """Validate an optional positive integer query limit."""
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"{field_name} must be a positive integer, got {limit!r}")
    return limit


def _normalize_title(title: str | None) -> str:
    """Validate and normalize a conversation title."""
    if title is None:
        return DEFAULT_CONVERSATION_TITLE
    if not isinstance(title, str):
        raise ValueError("Conversation title must be a string")
    cleaned = title.strip()
    if not cleaned:
        raise ValueError("Conversation title must not be empty")
    return cleaned


def _validate_role(role: str) -> str:
    """Validate that a message role is one of system, user, or assistant."""
    if not isinstance(role, str):
        raise ValueError("Message role must be a string")
    normalized = role.strip().lower()
    if normalized not in VALID_ROLES:
        allowed = ", ".join(VALID_ROLES)
        raise ValueError(f"Invalid message role {role!r}; expected one of: {allowed}")
    return normalized


def _validate_content(content: str) -> str:
    """Validate that message content is a non-empty string."""
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Message content must not be empty")
    return content


def create_conversation(db: DatabaseManager, title: str | None = None) -> Conversation:
    """Create and persist a new conversation record."""
    normalized_title = _normalize_title(title)
    now = _utc_now_iso()
    db.ensure_initialized()

    with db.session() as conn:
        cursor = conn.execute(
            """
            INSERT INTO conversations (title, created_at, updated_at)
            VALUES (?, ?, ?)
            """,
            (normalized_title, now, now),
        )
        conversation_id = int(cursor.lastrowid)

    return Conversation(
        id=conversation_id,
        title=normalized_title,
        created_at=now,
        updated_at=now,
    )


def get_conversation(db: DatabaseManager, conversation_id: int) -> Conversation | None:
    """Fetch a single conversation by ID, or None if it does not exist."""
    cid = _validate_conversation_id(conversation_id)
    db.ensure_initialized()

    with db.session() as conn:
        row = conn.execute(
            """
            SELECT id, title, created_at, updated_at
            FROM conversations
            WHERE id = ?
            """,
            (cid,),
        ).fetchone()

    if row is None:
        return None
    return Conversation(
        id=int(row["id"]),
        title=str(row["title"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def save_message(
    db: DatabaseManager,
    conversation_id: int,
    role: str,
    content: str,
) -> Message:
    """Append a validated message to an existing conversation."""
    cid = _validate_conversation_id(conversation_id)
    normalized_role = _validate_role(role)
    validated_content = _validate_content(content)
    now = _utc_now_iso()
    db.ensure_initialized()

    with db.session() as conn:
        existing = conn.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (cid,),
        ).fetchone()
        if existing is None:
            raise ConversationNotFoundError(f"Conversation {cid} does not exist")

        cursor = conn.execute(
            """
            INSERT INTO messages (conversation_id, role, content, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (cid, normalized_role, validated_content, now),
        )
        conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, cid),
        )
        message_id = int(cursor.lastrowid)

    return Message(
        id=message_id,
        conversation_id=cid,
        role=normalized_role,
        content=validated_content,
        created_at=now,
    )


def save_exchange(
    db: DatabaseManager,
    conversation_id: int,
    user_content: str,
    assistant_content: str,
) -> tuple[Message, Message]:
    """Persist a user message and the assistant reply in ONE transaction (Day 6).

    Either both rows are written or neither is, so a failure can never leave a
    half-saved turn behind, and retrying a failed turn never creates duplicates.
    """
    cid = _validate_conversation_id(conversation_id)
    user_text = _validate_content(user_content)
    reply_text = _validate_content(assistant_content)
    now = _utc_now_iso()
    db.ensure_initialized()

    with db.session() as conn:
        existing = conn.execute("SELECT id FROM conversations WHERE id = ?", (cid,)).fetchone()
        if existing is None:
            raise ConversationNotFoundError(f"Conversation {cid} does not exist")
        ids: list[int] = []
        for role, content in (("user", user_text), ("assistant", reply_text)):
            cursor = conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (cid, role, content, now),
            )
            ids.append(int(cursor.lastrowid))
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, cid))

    return (
        Message(id=ids[0], conversation_id=cid, role="user", content=user_text, created_at=now),
        Message(id=ids[1], conversation_id=cid, role="assistant", content=reply_text, created_at=now),
    )


def get_conversation_history(
    db: DatabaseManager,
    conversation_id: int,
    *,
    limit: int | None = None,
) -> list[Message]:
    """Retrieve messages for a conversation in chronological order."""
    cid = _validate_conversation_id(conversation_id)
    validated_limit = _validate_limit(limit)
    db.ensure_initialized()

    with db.session() as conn:
        existing = conn.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (cid,),
        ).fetchone()
        if existing is None:
            raise ConversationNotFoundError(f"Conversation {cid} does not exist")

        if validated_limit is None:
            rows = conn.execute(
                """
                SELECT id, conversation_id, role, content, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                """,
                (cid,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, conversation_id, role, content, created_at
                FROM (
                    SELECT id, conversation_id, role, content, created_at
                    FROM messages
                    WHERE conversation_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                )
                ORDER BY id ASC
                """,
                (cid, validated_limit),
            ).fetchall()

    return [
        Message(
            id=int(row["id"]),
            conversation_id=int(row["conversation_id"]),
            role=str(row["role"]),
            content=str(row["content"]),
            created_at=str(row["created_at"]),
        )
        for row in rows
    ]


def get_recent_conversations(
    db: DatabaseManager,
    limit: int = 20,
) -> list[Conversation]:
    """Retrieve recent conversations ordered from newest activity to oldest."""
    validated_limit = _validate_limit(limit)
    assert validated_limit is not None
    db.ensure_initialized()

    with db.session() as conn:
        rows = conn.execute(
            """
            SELECT id, title, created_at, updated_at
            FROM conversations
            ORDER BY updated_at DESC, id DESC
            LIMIT ?
            """,
            (validated_limit,),
        ).fetchall()

    return [
        Conversation(
            id=int(row["id"]),
            title=str(row["title"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )
        for row in rows
    ]


def rename_conversation(db: DatabaseManager, conversation_id: int, title: str) -> Conversation:
    """Rename an existing conversation (Day 7). Raises ConversationNotFoundError."""
    cid = _validate_conversation_id(conversation_id)
    normalized_title = _normalize_title(title)
    now = _utc_now_iso()
    db.ensure_initialized()

    with db.session() as conn:
        cursor = conn.execute(
            "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
            (normalized_title, now, cid),
        )
        if cursor.rowcount == 0:
            raise ConversationNotFoundError(f"Conversation {cid} does not exist")
        row = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?", (cid,)
        ).fetchone()

    return Conversation(
        id=int(row["id"]),
        title=str(row["title"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def count_messages(db: DatabaseManager, conversation_id: int) -> int:
    """Return the number of stored messages in a conversation (Day 7)."""
    cid = _validate_conversation_id(conversation_id)
    db.ensure_initialized()
    with db.session() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE conversation_id = ?", (cid,)
        ).fetchone()
    return int(row["n"])


def delete_conversation(db: DatabaseManager, conversation_id: int) -> bool:
    """Delete a conversation and its messages. Returns True if a row was removed."""
    cid = _validate_conversation_id(conversation_id)
    db.ensure_initialized()

    with db.session() as conn:
        cursor = conn.execute(
            "DELETE FROM conversations WHERE id = ?",
            (cid,),
        )
        return cursor.rowcount > 0


class ConversationMemory:
    """High-level conversation persistence facade bound to a DatabaseManager."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    @property
    def db(self) -> DatabaseManager:
        """Return the underlying DatabaseManager."""
        return self._db

    def create_conversation(self, title: str | None = None) -> Conversation:
        return create_conversation(self._db, title=title)

    def get_conversation(self, conversation_id: int) -> Conversation | None:
        return get_conversation(self._db, conversation_id)

    def save_message(self, conversation_id: int, role: str, content: str) -> Message:
        return save_message(self._db, conversation_id, role, content)

    def save_exchange(
        self, conversation_id: int, user_content: str, assistant_content: str
    ) -> tuple[Message, Message]:
        return save_exchange(self._db, conversation_id, user_content, assistant_content)

    def get_conversation_history(
        self,
        conversation_id: int,
        *,
        limit: int | None = None,
    ) -> list[Message]:
        return get_conversation_history(self._db, conversation_id, limit=limit)

    def get_recent_conversations(self, limit: int = 20) -> list[Conversation]:
        return get_recent_conversations(self._db, limit=limit)

    def delete_conversation(self, conversation_id: int) -> bool:
        return delete_conversation(self._db, conversation_id)

    def rename_conversation(self, conversation_id: int, title: str) -> Conversation:
        return rename_conversation(self._db, conversation_id, title)

    def count_messages(self, conversation_id: int) -> int:
        return count_messages(self._db, conversation_id)
