"""Generate docs/KAREN_Day6_Final_Audit_Report.pdf using only the standard library.

Run from the project root:  .\\.venv\\Scripts\\python.exe tools\\generate_day6_report.py

The figures below were copied from real runs on 2026-12-05 (Windows 11,
Python 3.11.5, project .venv, Ollama llama3.2:3b). Update them if re-running.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_pdf import build_pdf  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "docs" / "KAREN_Day6_Final_Audit_Report.pdf"

# (kind, text): kind in {"title","h1","p","b" (bullet),"code","sp"}
CONTENT: list[tuple[str, str]] = [
    ("title", "KAREN - Day 6 Final Audit Report"),
    ("p", "AI Orchestration, Prompt Management & Conversation Intelligence"),
    ("p", "Date: 2026-12-05 | Platform: Windows 11, Python 3.11.5 (project .venv) | Local AI: Ollama, llama3.2:3b"),
    ("p", "Overall status: COMPLETE"),

    ("h1", "1. Executive summary"),
    ("p", "Day 6 adds a dedicated AI orchestration layer on top of the Day 5 Ollama integration. Every AI turn now flows "
          "AssistantSession (governance) -> AIOrchestrator -> PromptManager + ContextBuilder -> OllamaProvider -> atomic "
          "persistence -> structured AIResult. Prompts are centralized, history is bounded/ordered/de-duplicated, failures "
          "are classified into stable error kinds and never leave partial or duplicate rows. All 129 automated tests pass "
          "(85 Day 1-5 regression + 44 new), and a real multi-turn conversation with the local model was verified (9/9 checks)."),

    ("h1", "2. Day 6 objectives"),
    ("b", "A. AI orchestration - DONE (karen.ai.orchestrator.AIOrchestrator)"),
    ("b", "B. Prompt management - DONE (karen.ai.prompts.PromptManager, PromptTemplates)"),
    ("b", "C. Conversation context management - DONE (karen.ai.context.ContextBuilder)"),
    ("b", "D. Structured AI responses - DONE (karen.ai.models.AIResult, ResponseContext.ai_result)"),
    ("b", "E. Error handling and reliability - DONE (AIErrorKind, atomic save_exchange)"),
    ("b", "F. Configuration - DONE (ConversationConfig + .env.example)"),

    ("h1", "3. Architecture changes"),
    ("code", "karen.chat -> AssistantSession.process_message   [PermissionPolicy + AuditLogger]\n"
             "              -> AIOrchestrator.run_turn\n"
             "                   |- PromptManager.prepare_user_message / system_prompt\n"
             "                   |- ConversationMemory.get_conversation_history(limit)\n"
             "                   |- ContextBuilder.build (order, dedupe, count + char limits)\n"
             "                   |- AIProvider.generate (OllamaProvider, localhost)\n"
             "                   |- process_response (clean, strip label, bound length)\n"
             "                   '- ConversationMemory.save_exchange (one transaction)\n"
             "              <- AIResult  -> ResponseContext.ai_result / SessionError.result"),
    ("b", "Governance stays in AssistantSession; the new ai.generate permission is evaluated and audited every turn."),
    ("b", "The model is called before anything is saved; user + assistant messages are written together or not at all."),
    ("b", "A conversation created only for a failed turn is removed (Day 5 behaviour preserved)."),
    ("b", "Without an AI provider the Day 3 code path is unchanged."),
    ("b", "Public APIs preserved: build_system_prompt(), ResponseContext fields, SessionError, AssistantSession.create()."),

    ("h1", "4. Files created"),
    ("b", "src/karen/ai/orchestrator.py - AIOrchestrator"),
    ("b", "src/karen/ai/context.py - ContextBuilder, ContextWindow"),
    ("b", "src/karen/ai/models.py - AIResult, AIErrorKind, USER_FACING_ERRORS"),
    ("b", "tests/test_day6_orchestration.py - 44 automated tests"),
    ("b", "tests/manual_ai_conversation_test.py - real local-model verification script"),
    ("b", "tools/generate_day6_report.py - this report generator (stdlib only)"),
    ("b", "docs/KAREN_Day6_Final_Audit_Report.pdf - this report"),

    ("h1", "5. Files modified"),
    ("b", "src/karen/config.py - ConversationConfig + 6 KAREN_* settings, validation"),
    ("b", "src/karen/ai/prompts.py - PromptManager, PromptTemplates, clean_text; build_system_prompt kept"),
    ("b", "src/karen/ai/errors.py, ollama.py - AIEmptyResponseError for blank model replies"),
    ("b", "src/karen/ai/__init__.py - exports new Day 6 symbols"),
    ("b", "src/karen/memory/conversations.py, memory/__init__.py - save_exchange() (atomic)"),
    ("b", "src/karen/governance/permissions.py - ('ai','generate') registered as allowed"),
    ("b", "src/karen/session.py - delegates to orchestrator; ai_result; SessionError.result; config history limit"),
    ("b", "src/karen/chat.py - --conversation, /history, /id, /help, installed-model hint, quiet console"),
    ("b", ".env.example - Day 6 settings; .env - KAREN_OLLAMA_MODEL=llama3.2:3b (no secrets)"),
    ("b", "README.md, docs/ARCHITECTURE.md, docs/DAILY_PROGRESS.md, docs/DEVELOPMENT_ROADMAP.md"),

    ("h1", "6. Dependencies"),
    ("p", "No new dependencies. Everything uses the Python 3.11 standard library (urllib, sqlite3, string.Template, "
          "unicodedata). Installed packages in .venv unchanged (sounddevice 0.5.6, cffi, pycparser, pytest 9.2.0). "
          "No models downloaded; llama3.2:3b was already installed."),

    ("h1", "7. Automated test results (Day 6)"),
    ("p", "Command: .venv\\Scripts\\python.exe -m pytest -v   ->   tests/test_day6_orchestration.py: 44 passed, 0 failed."),
    ("b", "Prompt construction / system prompt consistency / templates / no secrets in prompt: 7 tests"),
    ("b", "Context: empty, chronological order, count limit, char budget, no leading assistant turn, duplicates, long conversations, config: 8 tests"),
    ("b", "Orchestrator: success + persistence, context passing, history limit, empty message, empty AI reply, connection failure "
          "(fake + real OllamaProvider on closed port), timeout, model unavailable, unexpected errors, no detail leakage, "
          "persistence failure, atomic save, retry without duplicates, reply post-processing, logs without content, reply never executed: 19 tests"),
    ("b", "AssistantSession integration, governance & audit, configurable limit, Day 3 path, close/reopen: 10 tests"),

    ("h1", "8. Regression test results"),
    ("code", "test_day1_environment.py        6 passed\n"
             "test_day2_governance.py         4 passed\n"
             "test_day2_memory.py             7 passed\n"
             "test_day3_migrations_prefs.py  22 passed\n"
             "test_day3_session.py           17 passed\n"
             "test_day4_audio.py             10 passed\n"
             "test_day5_ai.py                19 passed\n"
             "test_day6_orchestration.py     44 passed\n"
             "TOTAL (pytest)                129 passed, 0 failed, 0 skipped (+11 subtests)\n"
             "python -m unittest discover    Ran 129 tests: OK\n"
             "python -m compileall src tests tools: OK\n"
             "Import check: 29/29 karen modules import"),
    ("p", "Baseline before Day 6 changes: 85 passed (Day 1-5)."),

    ("h1", "9. Manual verification results (real local model, not simulated)"),
    ("p", "Script: tests/manual_ai_conversation_test.py (isolated temporary SQLite DB). Model: llama3.2:3b."),
    ("code", "USER : Hello KAREN!\n"
             "KAREN: Hello! It's nice to meet you. How can I assist you today?   (16.1 s, cold start)\n"
             "USER : What did I just ask you?\n"
             "KAREN: You just greeted me, that's it. You didn't ask me anything specific.\n"
             "       How can I help you now?                                       (4.3 s, context_messages=2)\n"
             "Context sent for turn 2: system, user 'Hello KAREN!', assistant reply, user question\n"
             "(session closed and reopened)\n"
             "USER : Thanks! Please answer in one short sentence: what is your name?\n"
             "KAREN: I'm KAREN, your personal AI assistant."),
    ("p", "Checks: 9/9 PASS - same conversation id; correct turn-2 prompt order; reply uses earlier context; 6 messages stored "
          "in chronological order; stored user text exact; reopened session received prior context; name correct; SQLite "
          "integrity_check = ok; no foreign-key violations."),
    ("p", "Interactive CLI (python -m karen.chat, piped input, temp DB): two turns answered with context, /history listed 4 "
          "stored messages, /id = 1, clean exit code 0. With the uninstalled default model it exits with code 1 and suggests "
          "KAREN_OLLAMA_MODEL=llama3.2:3b."),

    ("h1", "10. Security and privacy audit"),
    ("b", "AssistantSession remains the only entry point; PermissionPolicy and AuditLogger unchanged in behaviour; ai.generate is audited."),
    ("b", "Model replies are untrusted text: cleaned, length-bounded and stored only; nothing parses or executes them. automation.* stays pending_confirmation."),
    ("b", "User text is sent only as a 'user' chat message, never interpolated into the system prompt; prompt includes rules against instruction override and secret disclosure."),
    ("b", "System prompt contains no API keys, URLs or paths (tested). Control characters stripped from input and output."),
    ("b", "Audit trail and orchestrator logs contain ids, counts and error kinds only - no message content (tested)."),
    ("b", "User-facing error messages are fixed strings - no exception text, hostnames or credentials (tested)."),
    ("b", "Ollama is reached on localhost only; the existing non-local URL warning is preserved. No data sent to external services."),
    ("b", "Failures never create partial/duplicate rows (atomic save_exchange; new empty conversation removed)."),
    ("b", ".env contains no secrets (only the local model name) and remains git-ignored."),

    ("h1", "11. Problems encountered and fixes"),
    ("b", ".env was empty, so KAREN defaulted to llama3.1:8b, which is not installed -> set KAREN_OLLAMA_MODEL=llama3.2:3b in .env; chat now lists installed models when the configured one is missing."),
    ("b", "Day 5 had been tested only in a Linux sandbox and live inference was 'pending' -> verified on this Windows machine during Day 6."),
    ("b", "On Windows, a refused localhost connection takes ~2 s, so a 2 s test timeout surfaced as 'timeout' -> test uses 5 s like Day 5."),
    ("b", "Empty model replies were indistinguishable from other response errors -> added AIEmptyResponseError (subclass, backward compatible)."),
    ("b", "Two separate save_message calls could leave a half-saved turn on a DB error -> added atomic save_exchange()."),
    ("b", "A shell-escaping slip briefly broke the new test file during editing -> fixed and re-run."),

    ("h1", "12. Remaining limitations"),
    ("b", "Context budget is character-based, not token-based."),
    ("b", "Duplicate prevention covers context de-duplication and atomic retry; there is no cross-request idempotency key, so a user deliberately sending the same text twice stores it twice (intended)."),
    ("b", "No streaming responses; first reply after model load can take ~15 s on this laptop."),
    ("b", "llama3.2:3b is a small model; answer quality and instruction following are limited."),
    ("b", "Cloud providers and the auto/local/cloud router are not implemented (ai_mode is informational)."),
    ("b", "No semantic long-term memory; no conversation summarisation for very long chats (older turns are simply dropped)."),
    ("b", "Built-in config default model is still llama3.1:8b (overridden via .env)."),
    ("b", "Folder is not a Git repository, so no Git status/diff could be recorded."),

    ("h1", "13. Day 7 recommendations"),
    ("b", "Implement the hybrid router (auto/local/cloud) with an explicit opt-in before any cloud call and redaction of secrets in outbound prompts."),
    ("b", "Add streaming output to the terminal chat to hide model latency."),
    ("b", "Add conversation management to the CLI: list/rename/delete conversations (delete via governed memory.delete_conversation)."),
    ("b", "Token-aware context budgeting and optional rolling summaries of older history."),
    ("b", "Health/startup check command (python -m karen --doctor) covering Ollama, model, DB integrity and config."),
    ("b", "Initialise a Git repository and commit Days 1-6 once reviewed."),
]



if __name__ == "__main__":
    n = build_pdf(CONTENT, OUT, "KAREN Day 6 Final Audit Report")
    print(f"Wrote {OUT} ({n} pages)")
