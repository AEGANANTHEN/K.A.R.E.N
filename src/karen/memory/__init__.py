"""Persistent memory module for KAREN.

Provides SQLite-backed database connection/session management and conversation
persistence (conversations and role-validated messages).
"""

from karen.memory.conversations import (
    DEFAULT_CONVERSATION_TITLE,
    VALID_ROLES,
    Conversation,
    ConversationMemory,
    ConversationNotFoundError,
    Message,
    create_conversation,
    delete_conversation,
    get_conversation,
    get_conversation_history,
    get_recent_conversations,
    save_message,
)
from karen.memory.database import DatabaseError, DatabaseManager

__all__ = [
    "Conversation",
    "ConversationMemory",
    "ConversationNotFoundError",
    "DEFAULT_CONVERSATION_TITLE",
    "DatabaseError",
    "DatabaseManager",
    "Message",
    "VALID_ROLES",
    "create_conversation",
    "delete_conversation",
    "get_conversation",
    "get_conversation_history",
    "get_recent_conversations",
    "save_message",
]
