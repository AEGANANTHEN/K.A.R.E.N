"""Generate docs/KAREN_Day7_Final_Audit_Report.pdf (stdlib only).

Figures copied from real runs on 2026-12-05 (Windows 11, Python 3.11.5,
project .venv, Ollama llama3.2:3b).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_pdf import build_pdf  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "docs" / "KAREN_Day7_Final_Audit_Report.pdf"

CONTENT: list[tuple[str, str]] = [
    ("title", "KAREN - Day 7 Final Audit Report"),
    ("p", "End-to-End Text Assistant Loop: streaming, conversation management, health check"),
    ("p", "Date: 2026-12-05 | Windows 11, Python 3.11.5 (.venv) | Ollama llama3.2:3b"),
    ("p", "Overall status: COMPLETE"),

    ("h1", "1. Executive summary"),
    ("p", "Day 7 completes the roadmap item 'end-to-end text assistant loop with persistent memory and governance "
          "checks'. Replies now stream token by token, conversations can be listed, opened, renamed and deleted "
          "through governed session methods, new conversations are titled automatically, and a read-only doctor "
          "command checks the whole installation. 164 automated tests pass (129 Day 1-6 + 35 Day 7) and live checks "
          "against the real model pass (Day 7: 10/10, Day 6 re-run: 9/9)."),

    ("h1", "2. Day 7 objectives (derived from the roadmap; no separate spec was supplied)"),
    ("b", "A. Streaming replies - DONE"),
    ("b", "B. Conversation management under governance - DONE"),
    ("b", "C. Automatic conversation titles - DONE"),
    ("b", "D. Read-only health check (python -m karen --doctor) - DONE"),
    ("b", "E. Tests, live verification, documentation, audit report - DONE"),
    ("p", "Out of scope by design: cloud providers and the auto/local/cloud router (Phase 3 per the Day 5 notes)."),

    ("h1", "3. Architecture changes"),
    ("b", "AIProvider.generate_stream(messages, on_token) with a default fallback; OllamaProvider streams NDJSON from /api/chat."),
    ("b", "OllamaProvider HTTP helper refactored into _call(path, payload, timeout, reader): errors while connecting or mid-stream map to AIError subclasses."),
    ("b", "AIOrchestrator.run_turn(on_token=): chunks stripped of control characters/ANSI escapes; callback failures isolated; persistence only after the full reply."),
    ("b", "AssistantSession: process_message(on_token=), list_conversations, open_conversation, rename_conversation, delete_conversation(confirmed=), make_conversation_title, ConversationSummary."),
    ("b", "Memory: rename_conversation(), count_messages(). Governance: memory.rename_conversation registered as allowed."),
    ("b", "karen.doctor: read-only checks; karen.__main__ gains --doctor."),
    ("b", "karen.chat refactored into ChatApp with injectable I/O (fully unit-testable)."),
    ("b", "Prompt: user profile labelled as background, used only when relevant."),

    ("h1", "4. Files created"),
    ("b", "src/karen/doctor.py"),
    ("b", "tests/test_day7_assistant_loop.py (35 tests)"),
    ("b", "tests/manual_day7_live_test.py (real-model verification)"),
    ("b", "tools/report_pdf.py (shared stdlib PDF writer), tools/generate_day7_report.py"),
    ("b", "docs/KAREN_Day7_Final_Audit_Report.pdf"),

    ("h1", "5. Files modified"),
    ("b", "src/karen/ai/provider.py, ollama.py, orchestrator.py, prompts.py"),
    ("b", "src/karen/session.py, src/karen/chat.py, src/karen/__main__.py"),
    ("b", "src/karen/memory/conversations.py, memory/__init__.py, governance/permissions.py"),
    ("b", "tools/generate_day6_report.py (now uses tools/report_pdf.py; Day 6 PDF content unchanged)"),
    ("b", "README.md, docs/ARCHITECTURE.md, docs/DAILY_PROGRESS.md, docs/DEVELOPMENT_ROADMAP.md"),

    ("h1", "6. Dependencies"),
    ("p", "None added. Standard library only. No models downloaded."),

    ("h1", "7. Automated test results (Day 7)"),
    ("p", "tests/test_day7_assistant_loop.py: 35 passed, 0 failed."),
    ("b", "Ollama streaming against a fake NDJSON server: success/order, non-stream path, error mid-stream, missing done, invalid JSON, empty stream, timeout mid-stream, model 404, unreachable (9)"),
    ("b", "Streaming through session: tokens + persistence, non-stream path, fallback provider, ANSI/control stripping, failure mid-stream saves nothing, broken callback keeps the turn (6)"),
    ("b", "Auto titles (2); conversation management + governance + audit privacy (6); doctor incl. read-only DB, corrupt DB, Ollama down, model missing, secret values hidden, bad config (6); ChatApp loop incl. delete confirmation and error messages (6)"),

    ("h1", "8. Regression test results"),
    ("code", "test_day1_environment.py        6 passed\n"
             "test_day2_governance.py         4 passed\n"
             "test_day2_memory.py             7 passed\n"
             "test_day3_migrations_prefs.py  22 passed\n"
             "test_day3_session.py           17 passed\n"
             "test_day4_audio.py             10 passed\n"
             "test_day5_ai.py                19 passed\n"
             "test_day6_orchestration.py     44 passed\n"
             "test_day7_assistant_loop.py    35 passed\n"
             "TOTAL pytest                  164 passed, 0 failed (+11 subtests)\n"
             "unittest discover             Ran 164 tests: OK\n"
             "compileall src tests tools    OK;  import check 30/30 modules"),

    ("h1", "9. Manual verification (real model)"),
    ("code", "USER : My favourite programming language is Python. Say hello in one sentence.\n"
             "KAREN: Hello, it's great to hear that you're a Python fan - how do you like using it\n"
             "       for projects and studies so far?   (27 chunks; first after 13.84 s cold start; 15.86 s total)\n"
             "USER : Which programming language did I say is my favourite? ...\n"
             "KAREN: You mentioned that your favourite programming language is Python."),
    ("p", "manual_day7_live_test.py: 10/10 PASS (multi-chunk stream, stored text = streamed text, auto title, context, "
          "list counts {1:4, 2:2}, rename, unconfirmed delete refused, confirmed delete, integrity ok / 0 orphans / 4 messages kept)."),
    ("p", "manual_ai_conversation_test.py (Day 6) re-run: 9/9 PASS."),
    ("p", "Real CLI (python -m karen.chat, piped input, temp DB): streamed answers with context, /rename, /new, /list, "
          "/delete 2 + 'yes', /open 1 showed history, exit code 0. The chat log file contained no message text."),
    ("p", "python -m karen --doctor on this laptop: READY, 11/11 OK (data/karen.db integrity ok, schema v2)."),

    ("h1", "10. Security and privacy audit"),
    ("b", "All new conversation operations go through PermissionPolicy and are audited with ids only (titles/content never audited - tested)."),
    ("b", "Deletion needs explicit confirmation: session API refuses without confirmed=True (audited pending_confirmation); CLI requires typing 'yes'."),
    ("b", "Streamed model output is untrusted: control characters and ANSI escape sequences removed before display; never executed."),
    ("b", "Doctor is read-only: SQLite opened with mode=ro, never creates/migrates the DB; reports names of configured API keys, never values (tested)."),
    ("b", "Failures mid-stream persist nothing; existing atomic save_exchange unchanged."),
    ("b", "No network access except localhost Ollama; no new dependencies."),

    ("h1", "11. Problems encountered and fixes"),
    ("b", "The 3B model kept mentioning the user's studies unprompted -> profile now labelled as background to use only when relevant (verified in a re-run)."),
    ("b", "Shell heredoc escaping corrupted one source line during editing -> fixed; later patches written as script files."),
    ("b", "Streaming errors could occur after the HTTP connection opened (outside the old try block) -> unified _call() maps mid-stream errors too."),

    ("h1", "12. Remaining limitations"),
    ("b", "Displayed streamed text is the raw (control-stripped) model output; the stored copy is additionally trimmed / label-stripped, so they can differ cosmetically."),
    ("b", "Cold-start latency ~14 s for the first token while Ollama loads the model."),
    ("b", "No cloud providers or router; no semantic memory; char-based context budget."),
    ("b", "Folder is still not a Git repository."),

    ("h1", "13. Day 8 recommendations"),
    ("b", "Start the voice pipeline (roadmap Days 8-11): text-to-speech output with a female voice and speech-to-text for recorded WAV files, using components already on Windows where possible (no model downloads)."),
    ("b", "Keep microphone use explicit (push-to-talk with consent) and route spoken turns through the same AssistantSession."),
]

if __name__ == "__main__":
    n = build_pdf(CONTENT, OUT, "KAREN Day 7 Final Audit Report")
    print(f"Wrote {OUT} ({n} pages)")
