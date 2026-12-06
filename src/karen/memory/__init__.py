"""Persistent memory module for KAREN.

Provides SQLite-backed database connection/session management, schema
versioning/migrations, conversation persistence, and user preference storage.
"""

from karen.memory.conversations import (
    DEFAULT_CONVERSATION_TITLE,
    VALID_ROLES,
    Conversation,
    ConversationMemory,
    ConversationNotFoundError,
    Message,
    count_messages,
    create_conversation,
    delete_conversation,
    get_conversation,
    get_conversation_history,
    get_recent_conversations,
    rename_conversation,
    save_exchange,
    save_message,
)
from karen.memory.database import DatabaseError, DatabaseManager
from karen.memory.migrations import (
    CURRENT_SCHEMA_VERSION,
    MigrationError,
    MigrationRecord,
    get_migration_history,
    get_schema_version,
    migrate,
)
from karen.memory.preferences import (
    DEFAULT_PREFERENCES,
    Preference,
    PreferenceError,
    PreferenceStore,
    delete_preference,
    get_all_preferences,
    get_preference,
    get_preference_record,
    seed_defaults,
    set_preference,
)

__all__ = [
    # conversations
    "Conversation",
    "ConversationMemory",
    "ConversationNotFoundError",
    "DEFAULT_CONVERSATION_TITLE",
    "Message",
    "VALID_ROLES",
    "count_messages",
    "create_conversation",
    "delete_conversation",
    "get_conversation",
    "get_conversation_history",
    "get_recent_conversations",
    "rename_conversation",
    "save_exchange",
    "save_message",
    # database
    "DatabaseError",
    "DatabaseManager",
    # migrations
    "CURRENT_SCHEMA_VERSION",
    "MigrationError",
    "MigrationRecord",
    "get_migration_history",
    "get_schema_version",
    "migrate",
    # preferences
    "DEFAULT_PREFERENCES",
    "Preference",
    "PreferenceError",
    "PreferenceStore",
    "delete_preference",
    "get_all_preferences",
    "get_preference",
    "get_preference_record",
    "seed_defaults",
    "set_preference",
]
