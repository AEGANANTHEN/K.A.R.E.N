"""Interactive manual test script for Day 2 SQLite conversation persistence.

Uses an isolated temporary SQLite database and never touches data/karen.db.
"""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karen.memory import ConversationMemory, DatabaseManager  # noqa: E402


def _prompt_non_empty_message() -> str:
    """Prompt the user until a non-empty message is entered."""
    while True:
        raw = input("Enter a message for KAREN: ").strip()
        if raw:
            return raw
        print("Message cannot be empty. Please enter at least one character.")


def _print_conversation(memory: ConversationMemory, conversation_id: int, heading: str) -> None:
    """Print conversation metadata and chronological messages."""
    convo = memory.get_conversation(conversation_id)
    if convo is None:
        raise RuntimeError(f"Conversation {conversation_id} was not found.")
    history = memory.get_conversation_history(conversation_id)

    print(f"\n--- {heading} ---")
    print(f"Conversation #{convo.id}: {convo.title} (updated: {convo.updated_at})")
    for msg in history:
        print(f"  [{msg.id}] ({msg.created_at}) {msg.role}: {msg.content}")


def run_manual_test() -> int:
    """Execute the 8-step manual SQLite persistence verification."""
    tmp_dir = tempfile.TemporaryDirectory()
    db_path = Path(tmp_dir.name) / "manual_test_karen.db"
    db: DatabaseManager | None = None
    reopened_db: DatabaseManager | None = None

    try:
        # 1. Initialize a temporary SQLite database.
        db = DatabaseManager(db_path)
        db.initialize()
        memory = ConversationMemory(db)
        print(f"[1/8] Initialized temporary SQLite database at: {db_path}")

        # 2. Ask the user to enter a message.
        user_message = _prompt_non_empty_message()
        print("[2/8] Message captured.")

        # 3. Save it as a user message.
        convo = memory.create_conversation("Manual Memory Persistence Test")
        saved_user = memory.save_message(convo.id, "user", user_message)
        print(f"[3/8] Saved user message (id={saved_user.id}) in conversation #{convo.id}.")

        # 4. Save a simulated assistant response.
        simulated_reply = (
            f"[Simulated Day 2 Reply] Received your message ({len(user_message)} chars). "
            "SQLite persistence is active."
        )
        saved_assistant = memory.save_message(convo.id, "assistant", simulated_reply)
        print(f"[4/8] Saved simulated assistant response (id={saved_assistant.id}).")

        # 5. Display the saved conversation.
        _print_conversation(memory, convo.id, "5/8 Saved Conversation (Initial Session)")

        # 6. Close and reopen the database.
        db.close()
        db = None
        reopened_db = DatabaseManager(db_path)
        reopened_db.initialize()
        reopened_memory = ConversationMemory(reopened_db)
        print("\n[6/8] Closed and reopened the temporary SQLite database.")

        # 7. Retrieve the conversation again to verify persistence.
        reloaded_history = reopened_memory.get_conversation_history(convo.id)
        if len(reloaded_history) != 2 or reloaded_history[0].content != user_message:
            raise AssertionError("Persisted conversation verification failed after reopen.")
        _print_conversation(
            reopened_memory,
            convo.id,
            "7/8 Retrieved Conversation (After Reopen - Persistence Verified)",
        )
        return 0
    finally:
        # 8. Close connections and clean up the temporary database.
        if db is not None:
            db.close()
        if reopened_db is not None:
            reopened_db.close()
        tmp_dir.cleanup()
        print(f"\n[8/8] Cleaned up temporary database directory (exists={db_path.exists()}).")


if __name__ == "__main__":
    raise SystemExit(run_manual_test())
