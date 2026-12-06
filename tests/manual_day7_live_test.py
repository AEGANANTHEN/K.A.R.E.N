"""Day 7 MANUAL verification against the REAL local model (not collected by pytest).

Run from the project root:
    .\\.venv\\Scripts\\python.exe tests\\manual_day7_live_test.py

Uses an isolated temporary database. Verifies real token streaming, context
across turns, conversation listing/renaming/deletion and database integrity.
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from karen.ai import AIError, OllamaProvider  # noqa: E402
from karen.config import load_config  # noqa: E402
from karen.memory import DatabaseManager  # noqa: E402
from karen.session import AssistantSession, SessionError  # noqa: E402


def check(label: str, ok: bool, results: list[bool]) -> None:
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")


def main() -> int:
    config = load_config(env_file=ROOT / ".env")
    print(f"Model: {config.local_model.model}")
    try:
        OllamaProvider(config.local_model).check_model()
    except AIError as exc:
        print(f"[BLOCKED] {exc}")
        return 2

    results: list[bool] = []
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "day7_live.db"
        with AssistantSession.create(config, db=DatabaseManager(db_path),
                                     ai=OllamaProvider(config.local_model)) as s:
            chunks: list[str] = []
            first_chunk_at: list[float] = []
            start = time.monotonic()

            def on_token(c: str) -> None:
                if not chunks:
                    first_chunk_at.append(time.monotonic() - start)
                chunks.append(c)
                sys.stdout.write(c)
                sys.stdout.flush()

            q1 = "My favourite programming language is Python. Say hello in one sentence."
            print(f"\nUSER : {q1}\nKAREN: ", end="")
            c1 = s.process_message(q1, on_token=on_token)
            total = time.monotonic() - start
            print(f"\n   ({len(chunks)} chunks, first after {first_chunk_at[0]:.2f}s, total {total:.2f}s)\n")
            check("reply arrived as multiple streamed chunks", len(chunks) > 1, results)
            check("first chunk arrived before the full reply finished", first_chunk_at[0] < total, results)
            check("stored reply equals streamed text", c1.ai_response == "".join(chunks).strip(), results)
            cid = c1.conversation_id
            title = s.memory.get_conversation(cid).title
            print(f"   auto title: {title!r}")
            check("conversation auto-titled from first message", title.startswith("My favourite programming"), results)

            chunks.clear()
            q2 = "Which programming language did I say is my favourite? Answer in one short sentence."
            print(f"\nUSER : {q2}\nKAREN: ", end="")
            start = time.monotonic()
            first_chunk_at.clear()
            c2 = s.process_message(q2, conversation_id=cid, on_token=on_token)
            print()
            check("streamed reply uses earlier context (mentions Python)", "python" in c2.ai_response.lower(), results)

            other = s.process_message("Reply with just the word OK.").conversation_id
            s.rename_conversation(cid, "Python chat")
            listing = s.list_conversations()
            print("\n   /list:")
            for c in listing:
                print(f"     {c.id:>3}  {c.message_count} msgs  {c.title}")
            check("list shows both conversations with counts",
                  {c.id: c.message_count for c in listing} == {cid: 4, other: 2}, results)
            check("rename persisted", s.memory.get_conversation(cid).title == "Python chat", results)
            try:
                s.delete_conversation(other)
                refused = False
            except SessionError:
                refused = True
            check("unconfirmed delete refused", refused and s.memory.get_conversation(other) is not None, results)
            s.delete_conversation(other, confirmed=True)
            check("confirmed delete removed conversation", s.memory.get_conversation(other) is None, results)

        conn = sqlite3.connect(db_path)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            orphans = conn.execute(
                "SELECT COUNT(*) FROM messages WHERE conversation_id NOT IN (SELECT id FROM conversations)"
            ).fetchone()[0]
            kept = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        finally:
            conn.close()
        check(f"SQLite integrity ok, no orphan messages, 4 messages kept ({integrity}, {orphans}, {kept})",
              integrity == "ok" and orphans == 0 and kept == 4, results)

    print(f"\nDay 7 live verification: {sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
