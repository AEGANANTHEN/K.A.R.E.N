"""Day 6 MANUAL verification: real local-model conversation with context.

Requires Ollama running with the model set in KAREN_OLLAMA_MODEL installed.
Not collected by pytest (file name does not start with ``test_``).

Run (PowerShell, from the project root):
    .\\.venv\\Scripts\\python.exe tests\\manual_ai_conversation_test.py
    .\\.venv\\Scripts\\python.exe tests\\manual_ai_conversation_test.py --use-project-db

By default an isolated temporary database is used so data/karen.db is untouched.
The script:
  1. Sends "Hello KAREN!" to the REAL model.
  2. Sends "What did I just ask you?" in the SAME conversation.
  3. Prints the exact context sent to the model for turn 2.
  4. Closes the session, reopens it, continues the same conversation.
  5. Verifies stored messages, order, IDs and database integrity.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from karen.ai import AIError, OllamaProvider  # noqa: E402
from karen.config import load_config  # noqa: E402
from karen.memory import DatabaseManager  # noqa: E402
from karen.session import AssistantSession  # noqa: E402


class RecordingOllama(OllamaProvider):
    """Real Ollama provider that also remembers what was sent (for display)."""

    last_messages: list = []

    def generate(self, messages):
        RecordingOllama.last_messages = list(messages)
        return super().generate(messages)


def check(label: str, ok: bool) -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--use-project-db", action="store_true", help="store in data/karen.db")
    args = ap.parse_args()

    config = load_config(env_file=ROOT / ".env")
    print(f"Model: {config.local_model.model} @ {config.local_model.base_url}")
    probe = OllamaProvider(config.local_model)
    try:
        probe.check_model()
    except AIError as exc:
        print(f"[BLOCKED] Local AI not ready: {exc}")
        return 2

    tmp = None
    if args.use_project_db:
        db_path = ROOT / config.database.path
    else:
        tmp = tempfile.TemporaryDirectory()
        db_path = Path(tmp.name) / "manual_day6.db"
    print(f"Database: {db_path}\n")

    results: list[bool] = []
    try:
        with AssistantSession.create(config, db=DatabaseManager(db_path),
                                     ai=RecordingOllama(config.local_model)) as s:
            t1 = "Hello KAREN!"
            print(f"USER : {t1}")
            c1 = s.process_message(t1)
            print(f"KAREN: {c1.ai_response}\n   ({c1.ai_result.provider}/{c1.ai_result.model}, "
                  f"{c1.ai_result.duration_seconds}s)\n")
            cid = c1.conversation_id

            t2 = "What did I just ask you?"
            print(f"USER : {t2}")
            c2 = s.process_message(t2, conversation_id=cid)
            print(f"KAREN: {c2.ai_response}\n   ({c2.ai_result.duration_seconds}s, "
                  f"context_messages={c2.ai_result.context_messages})\n")
            sent = RecordingOllama.last_messages
            print("Context sent to the model for turn 2:")
            for m in sent:
                preview = m.content if m.role != "system" else m.content[:70] + "..."
                print(f"   {m.role:9}: {preview}")
            print()
            results.append(check("same conversation id for both turns", c2.conversation_id == cid))
            results.append(check("turn-2 prompt = system + user1 + assistant1 + user2",
                                 [m.role for m in sent] == ["system", "user", "assistant", "user"]
                                 and sent[1].content == t1 and sent[-1].content == t2))
            results.append(check("model reply references the earlier question",
                                 any(w in c2.ai_response.lower() for w in ("hello", "introduc", "greet", "hi"))))

        # Re-open after a clean close and continue the same conversation.
        with AssistantSession.create(config, db=DatabaseManager(db_path),
                                     ai=RecordingOllama(config.local_model)) as s:
            t3 = "Thanks! Please answer in one short sentence: what is your name?"
            print(f"\n(reopened session) USER : {t3}")
            c3 = s.process_message(t3, conversation_id=cid)
            print(f"KAREN: {c3.ai_response}\n")
            hist = s.memory.get_conversation_history(cid)
            results.append(check("6 messages stored in chronological order",
                                 len(hist) == 6 and [m.role for m in hist] == ["user", "assistant"] * 3
                                 and [m.id for m in hist] == sorted(m.id for m in hist)))
            results.append(check("stored user turns match what was typed",
                                 [m.content for m in hist if m.role == "user"] == [t1, t2, t3]))
            results.append(check("reopened turn received prior context",
                                 len(RecordingOllama.last_messages) == 6))
            results.append(check("reply mentions the assistant name", "karen" in c3.ai_response.lower()))

        conn = sqlite3.connect(db_path)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        finally:
            conn.close()
        results.append(check(f"SQLite integrity_check == ok ({integrity})", integrity == "ok"))
        results.append(check("no foreign-key violations", fk == []))
    finally:
        if tmp is not None:
            try:
                tmp.cleanup()
            except OSError:
                pass

    passed = sum(results)
    print(f"\nManual verification: {passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
