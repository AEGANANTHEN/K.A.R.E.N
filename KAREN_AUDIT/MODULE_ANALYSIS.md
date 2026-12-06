# KAREN — Module Analysis

Per-module reference for every Python module in `src/karen/` (52 modules, 10,280 lines), written from
direct source inspection on 2026-12-06. For each module it gives: purpose, classes and key methods, public
functions, internal (`karen.*`) and external dependencies, and status (complete / incomplete / notes).

Conventions:
- "Implemented" means the code exists and was read. It does **not** mean it was verified working on hardware.
  See `TESTING_AND_QUALITY.md` for what tests actually exercise.
- `file:line` references point into `src/karen/` as of this audit.
- Sections were written in three passes (core/UI/memory, AI/voice, automation/security/governance/documents/
  productivity). `commands.py`, `autostart.py` and `ui/instance.py` are documented once, under automation/security.

## Package map

| Package / module | Role |
| --- | --- |
| `karen` (top level) | Entry points (`__main__`, `gui`), composition root (`app.KarenApp`), `session.AssistantSession`, `config`, terminal `chat`, `doctor`, `commands` router, `autostart` |
| `karen.memory` | SQLite manager, migrations (schema v3), conversations, preferences |
| `karen.ui` | PySide6 desktop app (`main_window.py`, 1,606 lines), launcher, single-instance pipe, theme, thread-pool workers |
| `karen.ai` | Provider ABC, Ollama provider, Anthropic provider + HybridRouter, orchestrator, prompts, context window, vision |
| `karen.voice` | Microphone, recorder, VAD endpointing, Windows/Whisper STT, Windows TTS, streaming speaker, PowerShell bridge, voice pipeline + wake word |
| `karen.automation` | Allowlisted desktop actions with sandbox/confirmation/undo; deterministic intent parser |
| `karen.security` | Offline URL analyzer + optional Safe Browsing |
| `karen.governance` | PermissionPolicy (static rule table), AuditLogger (redaction) |
| `karen.documents` | PDF/DOCX/TXT loading, chunking, keyword retrieval, summary/Q&A prompts |
| `karen.productivity` | Tasks, reminders, natural-time parsing, daily briefing |

## Module index

| Module | Lines |
| --- | --- |
| `src/karen/__init__.py` | 6 |
| `src/karen/__main__.py` | 53 |
| `src/karen/app.py` | 123 |
| `src/karen/config.py` | 458 |
| `src/karen/doctor.py` | 203 |
| `src/karen/gui.py` | 8 |
| `src/karen/session.py` | 632 |
| `src/karen/chat.py` | 512 |
| `src/karen/memory/__init__.py` | 84 |
| `src/karen/memory/database.py` | 190 |
| `src/karen/memory/migrations.py` | 193 |
| `src/karen/memory/conversations.py` | 402 |
| `src/karen/memory/preferences.py` | 217 |
| `src/karen/ui/__init__.py` | 5 |
| `src/karen/ui/__main__.py` | 140 |
| `src/karen/ui/theme.py` | 69 |
| `src/karen/ui/workers.py` | 76 |
| `src/karen/ui/main_window.py` | 1606 |
| `src/karen/ai/__init__.py` | 32 |
| `src/karen/ai/cloud.py` | 213 |
| `src/karen/ai/context.py` | 99 |
| `src/karen/ai/errors.py` | 31 |
| `src/karen/ai/models.py` | 90 |
| `src/karen/ai/ollama.py` | 214 |
| `src/karen/ai/orchestrator.py` | 214 |
| `src/karen/ai/prompts.py` | 152 |
| `src/karen/ai/provider.py` | 70 |
| `src/karen/ai/vision.py` | 107 |
| `src/karen/voice/__init__.py` | 58 |
| `src/karen/voice/_powershell.py` | 140 |
| `src/karen/voice/microphone.py` | 196 |
| `src/karen/voice/pipeline.py` | 316 |
| `src/karen/voice/recorder.py` | 407 |
| `src/karen/voice/speaker.py` | 242 |
| `src/karen/voice/stt.py` | 117 |
| `src/karen/voice/tts.py` | 187 |
| `src/karen/voice/vad.py` | 122 |
| `src/karen/voice/whisper_stt.py` | 193 |
| `src/karen/automation/__init__.py` | 15 |
| `src/karen/automation/actions.py` | 462 |
| `src/karen/automation/intents.py` | 102 |
| `src/karen/security/__init__.py` | 17 |
| `src/karen/security/url_analyzer.py` | 251 |
| `src/karen/governance/__init__.py` | 29 |
| `src/karen/governance/audit.py` | 258 |
| `src/karen/governance/permissions.py` | 128 |
| `src/karen/documents/__init__.py` | 221 |
| `src/karen/productivity/__init__.py` | 87 |
| `src/karen/productivity/tasks.py` | 283 |
| `src/karen/commands.py` | 107 |
| `src/karen/autostart.py` | 66 |
| `src/karen/ui/instance.py` | 77 |

---

## Package karen (core top-level modules)

### src/karen/__init__.py (6 lines)
**Purpose:** Package marker; exposes `__version__ = "1.0.0"`, `KarenConfig`, `load_config`.
**Internal imports:** `karen.config`. **External:** none.
**Status:** Complete. Note: importing `karen` imports `karen.config` (cheap; voice import only happens inside `load_config`).

### src/karen/__main__.py (53 lines)
**Purpose:** `python -m karen` — config summary or `--doctor`.
**Functions:** `_summary()` prints the active configuration; `main(argv=None)` argparse (`--doctor`) → `karen.doctor.main` or `_summary`.
**Internal imports:** `karen`, `karen.config`; lazy `karen.doctor`. **External:** argparse, sys.
**Status:** Complete for `python -m`. Incomplete/bugs: `main(argv=None)` parses `[]` (line 45), so the `karen` console script from pyproject ignores `--doctor`; summary text says TTS/wake word "not yet implemented" (lines 22, 24) — stale.

### src/karen/app.py (123 lines)
**Purpose:** Composition root `KarenApp` shared by GUI and CLI.
**Functions/classes:**
- `app_home()` — `%LOCALAPPDATA%\KAREN` when frozen (created), else `Path.cwd()`.
- `_truthy(value)` — env flag parsing.
- `KarenApp.__init__(config, provider, db, voice_factory, actions, env, logger)` — builds env dict (.env + os.environ), provider (`create_provider`), `AssistantSession.create`, injects audit into `HybridRouter._audit`, productivity, `URLGuardian`, `DesktopActions`, `DocumentAssistant`, `VisionAnalyzer`.
- `_roots()` — default user folders + `KAREN_ALLOWED_DIRS`.
- `create(**kw)` (classmethod) — load config, file logging, strip console handlers, construct.
- `voice()` — lazy `VoicePipeline` (Whisper/Windows STT + WindowsTTS); caches failure in `_voice_error`.
- `voice_error` (property), `ai_status()` (provider.check_model → (ok, text)), `cloud_status()`, `handle_command(text, confirm)` → `route_command`, `close()`.
**Internal imports:** ai.cloud, ai.provider, ai.vision, automation, commands, config (incl. private `_parse_env_file`), documents, memory, security, session; lazy voice, voice.pipeline.
**External:** logging, os, sys, pathlib.
**Status:** Complete. Notes: private-attribute injection (`provider._audit`); `.env` parsed twice (config + env); every path cwd-relative; voice init not thread-safe and never retried; no shutdown of voice pipeline/speaker in `close()`.

### src/karen/config.py (458 lines)
**Purpose:** Typed, validated configuration from defaults ← `.env` ← environment; logging setup.
**Classes:** `LocalModelConfig` (provider, base_url, model, timeout_seconds, num_ctx, keep_alive), `DatabaseConfig(path)`, `LoggingConfig` (+`log_file_path`), `AudioConfig` (validated in `__post_init__`), `ConversationConfig` (history/context/user/response limits, user_profile, system_prompt_extra), `SpeechConfig` (TTS/STT/Whisper/VAD/confirm settings, validated), `KarenConfig` (top level, validates choices). All `frozen=True, slots=True`.
**Functions:** `_parse_env_file`, `_parse_int`, `_parse_float`, `_parse_optional_device`, `_validate_choice`, `_parse_bool`, `_default_hotwords` (lazy import from voice), `load_config(env_file=None, environ=None)`, `configure_logging(config, enable_file=False)` (clears and re-adds handlers on the `karen` logger; plain `FileHandler`, no rotation).
**Internal imports:** lazy `karen.voice.whisper_stt` (layering inversion). **External:** dataclasses, logging, os, pathlib, typing.
**Status:** Complete. Notes: no schema for cloud/vision/guardian/allowed-dirs/wake-on-start keys (read ad hoc elsewhere); `.env` path cwd-relative; no log rotation; `activation_mode`/`wake_word` validated but not used for behaviour; `DEFAULT_USER_PROFILE` hard-codes a personal description; docstring claims voice not operational (stale).

### src/karen/doctor.py (203 lines)
**Purpose:** Read-only health check.
**Classes/functions:** `CheckResult(name, status, detail)`; `_check_python`, `_check_venv`, `_check_database` (URI `mode=ro`, integrity_check, schema version, counts), `_check_logs`, `_check_ollama` (reachability + model), `_check_speech` (TTS voice, STT engine availability, default mic); `run_checks(...)` (injectable factories), `format_report`, `main()` (exit 1 on FAIL).
**Internal imports:** config; lazy ai, memory.migrations, voice. **External:** os, sqlite3, sys, dataclasses, pathlib.
**Status:** Complete. Notes: checks `OPENAI_API_KEY`/`GEMINI_API_KEY` which nothing uses; no check for cloud enablement, vision model, Whisper model load, or `--home`/cwd mismatch; `_check_database` assumes `conversations`/`messages` exist only if listed.

### src/karen/gui.py (8 lines)
**Purpose:** PyInstaller entry (`KAREN.spec` Analysis target) → `karen.ui.__main__.main`.
**Internal imports:** karen.ui.__main__. **Status:** Complete.

### src/karen/session.py (632 lines)
**Purpose:** `AssistantSession` — governed conversation turns and conversation management.
**Functions/classes:**
- `make_conversation_title(text)` — single-line ≤60-char title from first message.
- `ConversationSummary` (id, title, created_at, updated_at, message_count); `SessionError(message, result=AIResult)`; `ResponseContext` (conversation_id, user_message_id, ai_response, history, preferences, permission_decision, audit_event_ids, schema_version, warnings, ai_result).
- `AssistantSession.__init__(config, db, memory, preferences, audit, policy, ai=, logger=)`; `create(config, db, ai, logger)` — migrate, build memory/prefs/audit/policy, seed defaults, audit `session_start`.
- Properties: `config, db, memory, preferences, audit, policy, ai, active_conversation, orchestrator, productivity` (lazy `ProductivityService`), `history_limit`.
- `process_message(user_input, conversation_id=, conversation_title=, on_token=)` — get/create conversation; AI path → `_process_with_ai`; legacy no-AI path saves user message and returns context.
- `_process_with_ai(...)` — 3 permission evaluations, `orchestrator.run_turn`, cleanup on failure, warnings, audit `process_turn`.
- `_discard_if_new`, `_require(action, target)`, `_existing(id)`.
- `list_conversations(limit)`, `open_conversation(id)`, `rename_conversation(id, title)`, `delete_conversation(id, confirmed=)`.
- `get_preference`, `set_preference` (audited), `close()` (audit `session_end`, provider.close, db.close), context-manager support.
**Internal imports:** ai.models, ai.orchestrator, ai.provider, config, governance.audit, governance.permissions, memory.conversations/database/migrations/preferences; lazy ai.prompts, productivity. **External:** logging, dataclasses, datetime, typing.
**Status:** Complete for current features. Notes: large Day-3 docstrings and default `ai_response` placeholder are stale; legacy no-AI path unreachable via KarenApp; `get_schema_version` + `preferences.all()` computed every turn but unused by callers; `list_conversations` N+1; `_active_conversation` mutated from any thread; no cancellation hook for an in-flight turn.

### src/karen/chat.py (512 lines)
**Purpose:** Terminal chat REPL with voice modes.
**Functions/classes:** `is_stop_phrase(text)`; constants `EXIT_WORDS`, `HELP`, `STOP_PHRASES`; `ChatApp(session, config, input_fn, write, stream, voice_factory, speak_replies, command_handler)` with `say`, `_parse_id`, `cmd_list`, `cmd_open`, `cmd_rename`, `cmd_delete` (typed "yes"), `cmd_history`, `cmd_stream`, `voice()`, `cmd_voices`, `cmd_speak`, `cmd_voice` (push-to-talk), `cmd_talk` (hands-free loop), `cmd_wake` (wake-word loop), `_open_speaker`, `_finish_speaking`, `announce`, `_voice_confirm`, `send(text, speak=, voice=)`, `handle(line)`, `run()`; `_parse_args`, `main(argv)`.
**Internal imports:** ai (AIError, OllamaProvider — the latter unused), config, session; lazy app, voice, voice.pipeline. **External:** argparse, logging, sys, typing, lazy threading.
**Status:** Complete. Notes: duplicated voice-loop logic with `MainWindow._run_voice_loop`; reminders checked only at start; `/wake` stop Event never set (Ctrl+C only); `is_stop_phrase` imported by the GUI from here.

## Package karen.memory

### src/karen/memory/__init__.py (84 lines)
**Purpose:** Re-exports the memory API (conversations, database, migrations, preferences).
**Internal imports:** memory.conversations/database/migrations/preferences. **Status:** Complete.

### src/karen/memory/database.py (190 lines)
**Purpose:** SQLite connection/session manager and base schema.
**Classes/functions:** `DatabaseError`; `SCHEMA_SQL` (conversations, messages, audit_events + 4 indexes); `_resolve_db_path(db_path, base_dir)`; `DatabaseManager(db_path, base_dir=, timeout=30.0)` with `from_config`, `db_path`, `is_memory`, `_open_connection` (mkdir parent, connect, Row factory, `foreign_keys=ON`, `journal_mode=WAL`), `session()` (connection-per-call, commit/rollback/close), `initialize`, `ensure_initialized`, `close`, context manager.
**Internal imports:** karen.config (TYPE_CHECKING only). **External:** sqlite3, contextlib, pathlib.
**Status:** Complete and simple. Notes: connection-per-operation overhead (PRAGMAs on every open); no pooling, no busy_timeout/synchronous tuning, no backup API, no checkpoint management; `:memory:` mode single-thread only; `close()` no-op for files.

### src/karen/memory/migrations.py (193 lines)
**Purpose:** Forward-only schema versioning.
**Classes/functions:** `CURRENT_SCHEMA_VERSION = 3`; `MigrationError(DatabaseError)`; `_MIGRATION_V1_STAMP` (schema_migrations), `_MIGRATION_V2` (user_preferences), `_MIGRATION_V3` (tasks, reminders); `_MIGRATIONS`; `MigrationRecord`; `_tables_exist`, `get_schema_version`, `_stamp_version`, `_split_sql_statements` (naive `;` split), `migrate(db, migrations=None)`, `get_migration_history`.
**Internal imports:** memory.database. **External:** dataclasses, datetime, lazy sqlite3.
**Status:** Complete for V1-V3. Notes: no downgrade/newer-DB guard in `migrate`, no checksums, naive statement splitting, migrations defined as inline strings in one module (productivity schema lives in memory package).

### src/karen/memory/conversations.py (402 lines)
**Purpose:** Conversation/message persistence.
**Classes/functions:** `VALID_ROLES`, `DEFAULT_CONVERSATION_TITLE`, `ConversationNotFoundError`, `Conversation`, `Message`; validators `_validate_conversation_id`, `_validate_limit`, `_normalize_title`, `_validate_role`, `_validate_content`; `create_conversation`, `get_conversation`, `save_message`, `save_exchange` (atomic pair), `get_conversation_history(limit=)`, `get_recent_conversations(limit)`, `rename_conversation`, `count_messages`, `delete_conversation`; façade `ConversationMemory` wrapping each.
**Internal imports:** memory.database. **External:** dataclasses, datetime.
**Status:** Complete. Notes: no search, offset pagination, bulk delete, export, or summary/metadata columns; `count_messages` per row drives N+1 in callers.

### src/karen/memory/preferences.py (217 lines)
**Purpose:** Key/value preference table.
**Classes/functions:** `DEFAULT_PREFERENCES` (6 keys); `PreferenceError`; `Preference(key, value, updated_at)`; `_validate_key` (≤64, `[A-Za-z0-9_.-]`), `_validate_value` (≤1024); `set_preference` (UPSERT), `get_preference`, `get_preference_record`, `delete_preference`, `get_all_preferences`, `seed_defaults(overwrite=)`; façade `PreferenceStore`.
**Internal imports:** memory.database. **External:** dataclasses, datetime, typing.
**Status:** Implemented but functionally unused — no behaviour reads these values (config/.env is authoritative). Comments about TTS/wake word "not yet implemented" are stale.

## Package karen.ui

### src/karen/ui/__init__.py (5 lines)
**Purpose:** Package docstring only (PySide6 imported lazily by submodules). **Status:** Complete.

### src/karen/ui/__main__.py (140 lines)
**Purpose:** GUI process entry: args, working directory, single instance, diagnostics, app/window construction, event loop.
**Functions:** `_install_diagnostics()` (logs/crash.log, stderr/stdout redirect, faulthandler, excepthook), `_note(message)`, `_parse_args(argv)` (`--minimized`, `--quit`, `--home`; unknown ignored), `main(argv)`.
**Internal imports (lazy):** karen.app, karen.ui.instance, karen.ui.main_window, karen.autostart. **External:** PySide6 (QApplication, QMessageBox, QTimer), argparse, datetime, faulthandler, os, sys, traceback, importlib.
**Status:** Complete. Notes: dev mode does not chdir without `--home` (cwd-relative data); crash log handle never closed; excepthook only logs; diagnostic hooks (`KAREN_SELFTEST_WAV`, `KAREN_IMPORT_PROBE`) mixed into production entry; `app.close()` in `finally` after event loop.

### src/karen/ui/theme.py (69 lines)
**Purpose:** Dark theme constants and Qt stylesheet.
**Contents:** colour constants (`BG, PANEL, PANEL_2, BORDER, TEXT, MUTED, ACCENT, ACCENT_2, OK, WARN, DANGER, USER_BUBBLE, ASSISTANT_BUBBLE, NOTE_BUBBLE`), `STYLESHEET` (f-string QSS by objectName), `BUBBLE_STYLE` (user/assistant/note/error), `RISK_COLORS` (keyed by URL-guardian classification strings).
**External:** none. **Status:** Complete. Notes: single hard-coded theme, no light mode/high-contrast/DPI handling; `RISK_COLORS` couples UI to guardian label strings.

### src/karen/ui/workers.py (76 lines)
**Purpose:** Run backend callables off the GUI thread.
**Classes:** `JobSignals(QObject)` — `done(object)`, `failed(str)`, `token(str)`, `event(str, object)`; `Job(QRunnable)` — runs `fn(signals, stop_event, *args)`, emits done/failed, swallows `RuntimeError` on emit after window close; `JobRunner` — `start(fn, *args, on_done, on_failed, on_token, on_event)` (keeps job in a set until done/failed), `stop_all()` (sets every stop event), `wait(ms)` (`QThreadPool.waitForDone`).
**External:** PySide6.QtCore, threading, traceback, sys.
**Status:** Complete but minimal. Notes: cooperative cancellation only (most jobs ignore `stop`); uses the *global* pool shared with any other Qt user; no job identity/dedup (e.g. multiple `refresh_status` jobs), no timeout, no progress typing; jobs whose emit raises are never removed from `_jobs`.

### src/karen/ui/main_window.py (1606 lines)
**Purpose:** The whole desktop UI: one `QMainWindow` with sidebar navigation, status pills, seven pages, voice loops, tray and shutdown. Talks to the backend through `KarenApp` and frequently directly to `app.session.*`, `app.productivity.*`, `app.actions.*`, `app.guardian`, `app.documents`, `app.vision`.
**Module helpers:** `app_icon()` (painted "K"), `label()`, `button()`, `card()`, `fade_in()` (opacity animation), `update_env_file(path, updates)` (rewrites `.env`, preserving other lines).
**Classes:**
- `Bubble(QFrame)` (111-158) — plain-text chat bubble (`Qt.PlainText`, never HTML); `_fit()` recomputes width from font metrics on every change; `append()`, `set_text()`.
- `ChatView(QScrollArea)` (161-194) — vertical bubble list with auto-scroll; `clear()`, `add(role, text, animate)`, `bubbles()`.
- `MainWindow(QMainWindow)` (201-1606):
  - Construction/infra: `__init__` (builds all pages eagerly, tray, 15 s reminder timer, initial refreshes, status job, 800 ms speech warm-up), `warm_up_speech` (Whisper preload on GUI thread), `_build_sidebar` (7 nav buttons, state label, power button), `_build_statusbar` (AI/Speech/Mic/Cloud pills, wake checkbox), `show_page`, `set_state`, `set_mic`, `ask` (modal Yes/No, test override), `info`, `refresh_status` (job).
  - **Chat page** `_page_chat` (396-448): conversation list + New/Rename/Delete, chat view, Speak-replies, Stop-speaking, Hands-free toggle, mic button, input, Send. Slots: `_convo_menu`, `refresh_conversations` (limit 50, GUI thread), `new_conversation`, `open_selected_conversation` (loads full history), `_selected_cid`, `rename_conversation`, `delete_conversation`, `send_clicked`, `confirm_action` (organize plan preview), `send_text` (routing + threading decision), `_command_done`, `_set_busy`, `_ai_turn` (streaming job + speaker), `_turn_failed`, `stop_speaking`, `_speak_text` (job), `_voice_or_warn`, `push_to_talk` (job), `toggle_talk`, `toggle_wake`, `_run_voice_loop` (long-running job with event protocol; 145 lines), `_speak_blocking`.
  - **Tasks & Reminders page** `_page_tasks` (881-943): task form (title, priority, due), table with done checkboxes, show-completed, Edit/Delete; reminder form, list, Delete; briefing box. Slots: `refresh_tasks`, `_task_item_changed`, `_selected_task_id`, `add_task`, `edit_task`, `delete_task`, `add_reminder`, `delete_reminder`, `show_briefing`, `check_reminders` (timer).
  - **Documents & Vision page** `_page_docs` (1065-1107): open document, ask/summarize with streamed output; screenshot analysis with vision status. Slots: `refresh_vision_status` (job), `open_document` (GUI thread parse), `_doc_job` (streaming job), `summarize_document`, `ask_document`, `analyze_screenshot` (job).
  - **Security page** `_page_security` (1183-1208): URL input, optional Safe Browsing checkbox, verdict + details. Slot: `analyze_url` (GUI thread; network if reputation ticked).
  - **Desktop page** `_page_desktop` (1223-1273): allowlisted app buttons, folder combo with List/Organize/Undo, file search, file table (double-click open), action history. Slots: `run_action` (GUI thread), `search_files` (job), `_fill_files`, `_open_table_file`, `refresh_action_history`.
  - **Memory & Audit page** `_page_memory` (1318-1342): stats, Refresh, Delete ALL, audit table (200 rows). Slots: `refresh_memory` (`list_conversations(limit=10000)` N+1 on GUI thread), `purge_memory` (loop delete).
  - **Settings page** `_page_settings` (1382-1438): model, personality, AI mode, voice, rate, silence, confirm policy, speak default, info text, Save; autostart and wake-on-start checkboxes. Slots: `_autostart_enabled`, `set_autostart`, `set_wake_on_start` (writes `.env`), `start_wake_if_configured`, `_load_voices` (job), `save_settings` (writes `.env`, restart required).
  - **Tray & shutdown:** `_setup_tray` (Show / Stop listening / Turn off), `bring_to_front`, `stop_listening`, `turn_off`, `closeEvent` (hide-to-tray or full shutdown: stop timer, speaker, jobs, `wait(8000)`).
**Internal imports:** automation (ACTIONS, APPS, ActionRequest, parse_intent), documents (SUPPORTED_EXTENSIONS, DocumentError, load_document), governance.permissions, productivity (PRIORITIES, ProductivityError), session (SessionError), ui.theme, ui.workers; lazy autostart, chat (`is_stop_phrase`), voice.pipeline. **External:** PySide6 QtCore/QtGui/QtWidgets, html (imported, unused), datetime (unused), pathlib.
**Status:** Functionally complete for v1 features (implemented; GUI not run in this audit). Incomplete/debt: god-class (~1400 lines in one class) mixing view, controller, threading and business rules; no model/view separation or view-models; many blocking backend calls on the GUI thread (desktop actions incl. organize file moves, document parsing, URL reputation lookups, DB refreshes, Whisper preload, speaker `stop()` joins, 8 s shutdown wait); cross-thread writes to `self.conversation_id`/`self.speaker`; AI/doc/vision jobs not cancellable; `Bubble.append` re-measures all text per token (quadratic on long replies); full conversation history rendered as widgets (no virtualisation/pagination); `parse_intent` evaluated twice per typed message (UI + router); settings only via `.env` rewrite + restart; no accessibility labels, keyboard shortcuts, i18n, or markdown rendering; streamed text is replaced by the cleaned final text at the end.

## Package karen.ai

### `src/karen/ai/__init__.py` (32 lines)
- **Purpose:** Package facade. It re-exports the error types, the result models, `OllamaProvider`, `AIOrchestrator`, the prompt helpers, `ContextBuilder` and the provider interface.
- **Classes and functions:** none of its own.
- **Internal imports:** `karen.ai.context`, `.errors`, `.models`, `.ollama`, `.orchestrator`, `.prompts`, `.provider`.
- **External dependencies:** none.
- **Status:** Complete, with stale parts.
  - The docstring (`:7`) says cloud providers "arrive in Phase 3", but `cloud.py` already exists.
  - `AnthropicProvider`, `HybridRouter`, `create_provider` and `VisionAnalyzer` are **not** exported; callers import `karen.ai.cloud` and `karen.ai.vision` directly.

### `src/karen/ai/cloud.py` (213 lines)
- **Purpose:** Optional Anthropic Claude provider, the local/cloud router, and the provider factory.
- **Functions:**
  - `redact_secrets(text)`: removes key=value secrets, Bearer tokens and known key prefixes using the regexes in `governance.audit`.
  - `create_provider(config, *, env=None, audit=None)`: returns `OllamaProvider` unless `KAREN_CLOUD_ENABLED` is truthy **and** `ANTHROPIC_API_KEY` is set (with `ai_mode` auto or cloud). Otherwise it returns `HybridRouter`. With `env=None` it reads `.env` from the CWD plus `os.environ`.
- **Classes:**
  - `AnthropicProvider(AIProvider)`:
    - `_post`: urllib POST to `/v1/messages` with `anthropic-version 2023-06-01`; maps HTTP and network errors to `AIError` subclasses.
    - `generate`: puts system messages into the `system` field, redacts content, drops leading non-user turns, uses `max_tokens` 1024, and concatenates the text blocks.
    - `is_available` always returns True; `list_models` returns `[model]`; `check_model` is a no-op.
    - No native streaming (it inherits the single-chunk default).
  - `HybridRouter(AIProvider)`:
    - Modes are local, cloud and auto.
    - `_route` calls local first; in auto mode it falls back to the cloud on `AIConnectionError`, `AIModelNotFoundError` or `AITimeoutError`.
    - `_cloud_call` audits `ai.cloud_request`.
    - Also provides `generate`, `generate_stream`, `is_available`, `list_models`, `check_model`, `describe`, `close` and `last_provider`.
- **Internal imports:** `karen.ai.errors`, `karen.ai.provider`, `karen.governance.audit` (private regexes); lazily `karen.ai.ollama` and `karen.config._parse_env_file`.
- **External dependencies:** stdlib only (`json`, `logging`, `time`, `urllib`).
- **Status:** Implemented. Tested with fakes (`test_final_features.py:389-455`). Not verified against the real API (README:30).
- **Gaps:**
  - The streaming fallback can duplicate tokens.
  - There are no retries.
  - The audit logger is injected through the private `_audit` (`app.py:52`).
  - The cloud timeout reuses the local timeout.
  - `max_tokens` is not configurable.
  - The `model` property is inaccurate after a fallback.

### `src/karen/ai/context.py` (99 lines)
- **Purpose:** Picks the conversation history to send to the model: bounded, ordered and de-duplicated.
- **Classes:**
  - `ContextWindow` (frozen dataclass): `messages`, `available`, `duplicates_removed`, `truncated`, and a `total_chars` property.
  - `ContextBuilder`:
    - `build(history, *, reserved_chars=0)`: keeps only user and assistant rows, sorts them by id, collapses consecutive duplicates, applies a newest-first character budget without cutting messages, and drops leading assistant turns.
    - `max_history_messages` property.
- **Internal imports:** `karen.ai.provider.ChatMessage`, `karen.config.ConversationConfig`, `karen.memory.conversations.Message`.
- **External dependencies:** stdlib.
- **Status:** Complete for its design. Tested (`test_day6_orchestration.py`).
- **Notes:** The budget counts characters, not tokens. There is no summarisation or retrieval.

### `src/karen/ai/errors.py` (31 lines)
- **Purpose:** The AI exception hierarchy.
- **Classes:**
  - `AIError(RuntimeError)`, the base.
  - Subclasses: `AIConnectionError`, `AITimeoutError`, `AIModelNotFoundError`, `AIResponseError`, `AIInputError(AIError, ValueError)`.
  - `AIEmptyResponseError(AIResponseError)`.
- **Internal imports:** none. **External dependencies:** none.
- **Status:** Complete. Note that `vision.py` does not use these types.

### `src/karen/ai/models.py` (90 lines)
- **Purpose:** Structured turn results and fixed user-facing error text.
- **Classes and constants:**
  - `AIErrorKind`: string constants `invalid_input`, `ai_unavailable`, `model_unavailable`, `timeout`, `empty_response`, `provider_error`, `persistence_failed`, `context_unavailable`.
  - `USER_FACING_ERRORS`: a dict from kind to message.
  - `AIResult` (frozen dataclass): success, text, ids, provider/model, context stats, truncation flags, duration. `failure(kind, ...)` is a classmethod.
- **Internal imports:** none. **External dependencies:** stdlib.
- **Status:** Complete. One gap: the `AI_UNAVAILABLE` text always names Ollama, even for cloud failures.

### `src/karen/ai/ollama.py` (214 lines)
- **Purpose:** Local Ollama provider using stdlib urllib.
- **Classes:**
  - `OllamaProvider(AIProvider)`:
    - `__init__` validates the provider, the URL and the model name. A non-local host triggers a warning only.
    - `_request` is a JSON helper.
    - `_call` maps HTTP, timeout and network errors to `AIError` subclasses, including errors raised mid-stream.
    - `is_available` uses `GET /api/tags` with a 5 s timeout and never raises.
    - `list_models`.
    - `check_model` accepts the name with or without `:latest`.
    - `_payload` builds model, messages, stream, `options.num_ctx` and `keep_alive`.
    - `_raise_for_error_field`.
    - `generate_stream` parses the NDJSON stream, calls `on_token` per chunk, and requires `done`.
    - `generate`.
    - `close` only sets a flag.
- **Internal imports:** `karen.ai.errors`, `karen.ai.provider`, `karen.config.LocalModelConfig`.
- **External dependencies:** stdlib only.
- **Status:** Complete. Tested with fakes (`test_day5_ai.py`, `test_day7_assistant_loop.py`). README:18 says it was verified live; that could not be re-verified here.
- **Notes:**
  - No sampling options are sent (temperature and so on).
  - No connection reuse.
  - Generation cannot be cancelled.
  - Any HTTP 404 is mapped to "model not found".

### `src/karen/ai/orchestrator.py` (214 lines)
- **Purpose:** Runs one AI turn end to end: validate, history, prompt, provider call, clean-up, atomic persistence. Expected failures never raise.
- **Functions:** `_error_kind_for(exc)` maps an exception to an `AIErrorKind`.
- **Classes:**
  - `AIOrchestrator`:
    - Properties: `provider`, `prompts`, `provider_name`, `model_name`.
    - `build_messages(user_text, history)` returns system + window + user.
    - `process_response(raw)` cleans the text, strips one "KAREN:"/"assistant:" label, and truncates to `max_response_chars`.
    - `run_turn(conversation_id, user_input, *, include_history, on_token)` returns an `AIResult`. `on_token` chunks are passed through `strip_control_chars`, and callback errors are swallowed.
- **Internal imports:** `karen.ai.context`, `.errors`, `.models`, `.prompts`, `.provider`, `karen.config.KarenConfig`, `karen.memory.conversations`, `karen.memory.database.DatabaseError`.
- **External dependencies:** stdlib (`logging`, `re`).
- **Status:** Complete. Tested (`test_day6_orchestration.py`).
- **Notes:**
  - Governance lives in the caller (`session.py:418-495`).
  - Streamed text is shown before the reply is validated and persisted.
  - There is no tool-call loop.

### `src/karen/ai/prompts.py` (152 lines)
- **Purpose:** Central system prompt, personality styles, and input sanitising.
- **Constants:** `PERSONALITY_STYLES` (balanced, professional, friendly, concise), `IDENTITY_TEMPLATE`, `RESPONSE_INSTRUCTIONS`, `SAFETY_INSTRUCTIONS`.
- **Functions:**
  - `strip_control_chars(text)` keeps `\n` and `\t` and does not trim.
  - `clean_text(text)` applies NFC, normalises CR, removes control characters and strips.
  - `_single_line`.
  - `build_system_prompt(config)` is a Day 5 compatibility wrapper.
- **Classes:**
  - `PromptTemplates` (frozen dataclass of templates).
  - `PromptManager`:
    - `system_prompt()` builds identity, optional profile, style, response, safety and optional extra instructions.
    - `prepare_user_message(text)` validates and cleans; it raises `AIInputError`.
    - `personality_style()`.
    - `max_user_message_chars`.
- **Internal imports:** `karen.ai.errors.AIInputError`, `karen.config.KarenConfig`.
- **External dependencies:** stdlib.
- **Status:** Complete, but some content is out of date.
  - The prompt says KAREN "cannot yet open apps, read files, run commands or browse the web" (`:49-50`), which contradicts the command router.
  - It says she runs "locally" even in cloud mode (`:39-41`).

### `src/karen/ai/provider.py` (70 lines)
- **Purpose:** The interface every AI backend implements.
- **Classes and types:**
  - `TokenCallback` type alias.
  - `VALID_CHAT_ROLES`.
  - `ChatMessage` (frozen): validates the role and requires non-empty content.
  - `AIResponse` (frozen): text, model, provider, duration.
  - `AIProvider(ABC)`:
    - abstract `is_available`, `list_models`, `check_model`, `generate`;
    - `generate_stream` has a default single-chunk implementation;
    - `close` is a no-op.
- **Internal imports:** none. **External dependencies:** stdlib.
- **Status:** Complete for text chat. Missing: tools or function calling, structured output, cancellation, usage or token metrics, async support.

### `src/karen/ai/vision.py` (107 lines)
- **Purpose:** Screenshot or image description through a local Ollama vision model.
- **Constants:** `IMAGE_EXTENSIONS`, `MAX_IMAGE_BYTES` (15 MB), `_MAGIC`, `VISION_PROMPT` (hard-codes "You are KAREN").
- **Functions:** `load_image(path)` checks the extension, size and magic bytes and returns the image bytes.
- **Classes:**
  - `VisionUnavailableError(RuntimeError)`.
  - `VisionStatus` (frozen): available, model, reason.
  - `VisionAnalyzer`:
    - `_post`.
    - `status()` calls `POST /api/show` and requires `"vision"` in the model's capabilities.
    - `analyze(image_path, question, on_token)` re-runs `status()`, then streams `/api/chat` with base64 images and `keep_alive` set to 10m.
- **Internal imports:** none.
- **External dependencies:** stdlib (`base64`, `json`, `urllib`).
- **Status:** Implemented. Tested with fakes (`test_final_features.py`). Not working until a vision model is installed (README:31).
- **Notes:**
  - No governance or audit.
  - Uses `RuntimeError` instead of the `AIError` types.
  - Any HTTP error is reported as "not installed".
  - The model name comes from the raw env (`app.py:61`).
  - No screen capture: the user picks a file.

## Package karen.voice

### `src/karen/voice/__init__.py` (58 lines)
- **Purpose:** Package facade. It re-exports the speech errors, microphone helpers, recorder, STT and TTS engines, and the Whisper factory.
- **Classes and functions:** none of its own.
- **Internal imports:** `karen.voice._powershell`, `.microphone`, `.recorder`, `.stt`, `.tts`, `.whisper_stt`.
- **External dependencies:** none directly, but importing it imports `karen.config`.
- **Status:** Complete, with stale parts.
  - The docstring (`:10`) says "wake-word detection is not yet implemented", but it exists in `pipeline.py`.
  - `pipeline`, `speaker` and `vad` are not re-exported.

### `src/karen/voice/_powershell.py` (140 lines)
- **Purpose:** Runs constant PowerShell System.Speech scripts safely. Data travels as base64 JSON over stdin and stdout.
- **Classes:** `SpeechError(RuntimeError)`, `SpeechUnavailableError`, `SpeechTimeoutError`.
- **Functions:**
  - `_powershell_exe()`: finds the binary with `shutil.which`, falling back to `%SystemRoot%\System32\WindowsPowerShell\v1.0`.
  - `run_powershell(script_body, payload, timeout)`: one-shot `-EncodedCommand -NoProfile -NonInteractive` with `CREATE_NO_WINDOW`; maps timeouts, OS errors and non-zero exits to speech errors.
  - `decode_result(stdout)`: decodes base64 JSON and maps an `{error}` result.
  - `start_powershell(script)`: starts a persistent line-based `Popen` (ASCII, line-buffered, stderr discarded).
  - `encode_line(payload)`.
- **Constants:** `PS_PROLOGUE` and `PS_EPILOGUE` (decode `$req`, `Add-Type System.Speech`, `Send-Result`).
- **Internal imports:** none.
- **External dependencies:** stdlib (`subprocess`, `base64`, `json`, `shutil`); needs Windows `powershell.exe` at runtime.
- **Status:** Complete. Tested with fake runners (`test_day8_voice.py`).
- **Notes:** Windows-only by design. A process start is paid on every call.

### `src/karen/voice/microphone.py` (196 lines)
- **Purpose:** Discover, select and validate microphones.
- **Classes:**
  - `MicrophoneError(RuntimeError)`, `NoMicrophoneFoundError`, `DeviceNotFoundError`.
  - `AudioDeviceInfo` (frozen): id, name, channels, default rate, host API, `is_default`.
- **Functions:**
  - `_get_backend` imports `sounddevice` lazily, or uses an injected backend.
  - `list_input_devices`.
  - `get_default_input_device`.
  - `select_input_device(device)`: default, then id, then exact name, then substring.
  - `validate_input_device(device, sample_rate, channels)`: checks the channel count and calls `check_input_settings` for int16.
  - `format_device_table`.
- **Internal imports:** none.
- **External dependencies:** `sounddevice` (optional, lazy) and PortAudio.
- **Status:** Complete. Tested with a fake backend (`test_day4_audio.py`). Manual test: `manual_microphone_test.py`.

### `src/karen/voice/pipeline.py` (316 lines)
- **Purpose:** Governed voice orchestration: listen (record and STT), speak (streaming or one-shot), spoken yes/no confirmation, the wake-word loop, and a legacy full turn.
- **Module-level items:**
  - `_WAKE_RE`: the regex is hard-coded and ignores `config.wake_word`. It requires a greeting followed by a Karen-like name at the start of the utterance.
  - `_YES_RE` and `_NO_RE`.
  - `parse_yes_no(text)`: any refusal word anywhere gives False, a yes word at the start gives True, anything else gives None.
  - `match_wake_word(text)`: returns the rest of the utterance, or None.
  - `VoiceErrorKind`: `no_consent`, `permission_denied`, `recording_failed`, `no_speech`, `stt_unavailable`, `stt_failed`.
- **Classes:**
  - `VoiceError(RuntimeError)` with a `.kind` attribute.
  - `VoiceTurnResult` (frozen).
  - `VoicePipeline`:
    - `_require(action)`: calls `policy.evaluate("voice", action)` and raises unless ALLOWED.
    - `needs_confirmation(t)`: always, never, or auto when confidence is below 0.75.
    - `listen(duration_seconds, explicit_user_consent, until_silence)`:
      - checks consent (a refusal is audited);
      - checks `record_audio` and `transcribe` permissions;
      - calls `record_until_silence` or `record`;
      - a `no_speech` end skips STT;
      - transcribes, deletes the WAV unless `keep_recordings`, and audits `transcribe_result`.
    - `_audit_transcription`.
    - `open_speaker()`: governed `TTSEngine.open_stream`; returns None on failure.
    - `speak(text)`: one-shot; never raises.
    - `confirm_by_voice(question, on_listening, attempts=2)`: speaks the question, listens for up to 8 s with until-silence, parses yes/no; anything unclear counts as no.
    - `wait_for_wake_word(stop, explicit_user_consent, on_listening)`: loops VAD segments (6 s cap), runs STT and regex matching, deletes segments, and audits detections.
    - `run_turn(...)`: the legacy Day 8 full turn (listen, confirm, `session.process_message`, speak).
- **Internal imports:** `karen.governance.permissions.PermissionDecision`, `karen.session` (`AssistantSession`, `ResponseContext`), `karen.voice._powershell`, `.microphone`, `.recorder`, `.stt`, `.tts`; lazily `karen.voice.vad`.
- **External dependencies:** stdlib (`re`, `threading`, `logging`).
- **Status:** Implemented. Tested with fakes (`test_day8_voice.py`, `test_day9_handsfree.py`, `test_final_features.py`, `test_final_voice_actions.py`). The wake word has not been verified by hand (README:24).
- **Gaps:**
  - The wake word is "STT on every segment", not a keyword spotter.
  - The wake loop does not check the `transcribe` permission.
  - `config.wake_word` and `activation_mode` are unused.
  - `run_turn` and `speak` are unused by the GUI and CLI.
  - No barge-in.

### `src/karen/voice/recorder.py` (407 lines)
- **Purpose:** Consent-gated, time-limited microphone capture to 16-bit PCM WAV, optionally with an end-of-speech detector.
- **Classes:**
  - `AudioRecordingError(RuntimeError)`, `AudioValidationError(ValueError)`.
  - `RecordingResult` (frozen): path, device, format, duration, frames, size, `created_at`.
  - `AudioRecorder`:
    - `from_config`.
    - Properties: `config`, `status`, `is_recording`, `last_error`.
    - `start_recording(duration_seconds, output_path, explicit_user_consent, endpoint)`: opens a `RawInputStream` int16 callback that stores chunks and feeds the endpoint; a cap `threading.Timer` enforces the time limit.
    - `_on_duration_elapsed`.
    - `stop_recording()`: stops and closes the stream, writes the WAV and validates it.
    - `record(...)`: fixed duration.
    - `record_until_silence(max_duration_seconds, ..., vad_settings)`: returns `(RecordingResult, EndpointDetector)`.
- **Functions:**
  - `validate_wav_file(path, expected_sample_rate, expected_channels, min_frames)`: checks the header and 16-bit format, and returns stats.
  - `cleanup_recording(path)`.
- **Internal imports:** `karen.config.AudioConfig` (and `KarenConfig` for type checking), `karen.voice.microphone`; lazily `karen.voice.vad`.
- **External dependencies:** `sounddevice` (through the microphone helpers), stdlib `wave`, `threading`, `datetime`.
- **Status:** Complete. Tested with fake backends (`test_day4_audio.py`, `test_day9_handsfree.py`).
- **Notes:**
  - Each utterance goes through disk.
  - A new stream is opened and the device re-validated for every utterance.
  - File names have one-second resolution.
  - `_status` is not protected by a lock.

### `src/karen/voice/speaker.py` (242 lines)
- **Purpose:** Speaks sentence by sentence while the reply is still streaming, with immediate stop.
- **Classes:**
  - `SentenceSplitter`: `feed(chunk)` returns complete sentences (split on `.!?…` plus closing quotes before whitespace, or on newlines); `flush()`.
  - `CallableSpeechBackend`: wraps a `speak(text)` callable; `abort` and `close` do nothing.
  - `PowerShellSpeechServer`:
    - one persistent `powershell` process (`_SERVER_SCRIPT`);
    - `_start` sends init and waits for "ready" (a stdout pump thread fills a queue);
    - `_send`; `_expect(ok, timeout)` kills the process on timeout;
    - `speak(text)` sends a base64 JSON line and waits for "ok";
    - `abort()` kills the process; `close()` sends "quit" and waits 5 s.
  - `StreamingSpeaker`:
    - a daemon worker thread speaks queued sentences under a shared `max_chars` budget, using `prepare_speech_text` per sentence;
    - `feed`, `say`, `finish(timeout)` (returns success), `stop()` (flushes, aborts the backend, joins 5 s);
    - attributes `spoken` and `error`.
- **Internal imports:** `karen.voice._powershell`; lazily `karen.voice.tts.prepare_speech_text`.
- **External dependencies:** stdlib (`queue`, `threading`, `re`); Windows PowerShell at runtime.
- **Status:** Complete. Tested with fakes, including the protocol (`test_day9_handsfree.py:225-360`). README:22 reports it was heard by the user.
- **Notes:**
  - One PowerShell process per reply.
  - Newline splitting means fenced code is spoken in streaming mode.
  - Abbreviations split sentences.

### `src/karen/voice/stt.py` (117 lines)
- **Purpose:** The STT interface and the offline Windows dictation engine.
- **Classes:**
  - `NoSpeechDetectedError(SpeechError)`.
  - `Transcription` (frozen): text, confidence, segments, engine.
  - `STTEngine(ABC)`: abstract `is_available` and `transcribe`.
  - `WindowsSTT`:
    - `installed_cultures()`.
    - `is_available()` checks that `stt_culture` is installed.
    - `transcribe(wav)` validates the WAV and runs a PowerShell `SpeechRecognitionEngine` with `DictationGrammar` over the file, using a `Recognize()` loop of up to 500 phrases. Confidence is the mean.
- **Constants:** `_AVAILABLE_SCRIPT`, `_TRANSCRIBE_SCRIPT`.
- **Internal imports:** `karen.config.KarenConfig`, `karen.voice._powershell`, `karen.voice.recorder`.
- **External dependencies:** Windows System.Speech through PowerShell.
- **Status:** Complete. Tested with a fake runner (`test_day8_voice.py`). The docstring (`:5-6`) about adding Whisper "later" is stale.
- **Notes:** A new process per transcription. Accuracy is described as "moderate" in the module's own docstring.

### `src/karen/voice/tts.py` (187 lines)
- **Purpose:** The TTS interface and the Windows System.Speech synthesizer.
- **Classes:**
  - `VoiceInfo` (frozen): name, gender, culture.
  - `TTSEngine(ABC)`:
    - abstract `list_voices`, `speak`, `synthesize_to_wav`;
    - `voice_name`;
    - `open_stream(max_chars)` defaults to a `StreamingSpeaker` over `CallableSpeechBackend(self.speak)`.
  - `WindowsTTS`:
    - `list_voices()` uses PowerShell.
    - `select_voice()` (cached): exact `KAREN_TTS_VOICE` if set, else `preferred_voice` gender, English-first.
    - `voice_name`.
    - `_run(text, path)`: one-shot PowerShell `_SPEAK_SCRIPT`.
    - `speak`.
    - `open_stream(max_chars, launcher)` uses `PowerShellSpeechServer` and `StreamingSpeaker`.
    - `synthesize_to_wav` writes 16 kHz mono 16-bit.
- **Functions:** `prepare_speech_text(text, max_chars)` removes code blocks, URLs, markdown and control characters, and cuts at a sentence boundary.
- **Internal imports:** `karen.config.KarenConfig`, `karen.voice._powershell`; lazily `karen.voice.speaker`.
- **External dependencies:** Windows System.Speech through PowerShell.
- **Status:** Complete. Tested with fakes (`test_day8_voice.py`).
- **Notes:**
  - `synthesize_to_wav` is used only by tests and manual scripts.
  - The first `select_voice` spawns PowerShell synchronously; it can run on the GUI thread.
  - No neural or third-party TTS.

### `src/karen/voice/vad.py` (122 lines)
- **Purpose:** Energy-based end-of-speech detection for live PCM.
- **Classes:**
  - `VADSettings` (frozen, validated): `silence_seconds` 0.9, `no_speech_timeout` 6.0, `min_speech_seconds` 0.15, `calibration_seconds` 0.3, `threshold_factor` 3.0, `min_threshold` 250 and `max_threshold` 2500, `max_noise_floor` 500, `frame_ms` 30.
  - `EndpointDetector`:
    - `feed(pcm)` frames the audio and returns True when finished.
    - `_process` handles calibration: the noise floor is the 20th percentile capped at 500; the threshold is noise × 3 clamped to the min/max; calibration frames are then re-classified.
    - `_classify` handles voiced and silence runs and the end reasons `"silence"` and `"no_speech"`.
    - Attributes `finished`, `threshold`, `speech_started`, `speech_seconds`, `end_reason`.
- **Functions:** `frame_rms(frame)` is a pure-Python RMS over int16 samples.
- **Internal imports:** none. **External dependencies:** stdlib (`array`, `math`).
- **Status:** Complete. Tested with synthetic audio (`test_day9_handsfree.py:79-130`).
- **Notes:** Energy only; the threshold does not adapt after calibration; noise can trigger it; Python loop per sample.

### `src/karen/voice/whisper_stt.py` (193 lines)
- **Purpose:** Offline Whisper STT through faster-whisper on CPU, plus the engine factory.
- **Constants:** `MODEL_PREFERENCE = ("small.en","base.en")`, `DEFAULT_HOTWORDS = "KAREN"`, `TARGET_PEAK = 0.7`, `MAX_GAIN = 8.0`.
- **Functions:**
  - `whisper_model_present(dir)` checks for `model.bin` and `config.json`.
  - `whisper_package_available()` uses `find_spec`.
  - `create_stt_engine(config, **kwargs)` picks windows, whisper, or auto (Whisper if available, else Windows).
- **Classes:**
  - `WhisperSTT(STTEngine)`:
    - `_resolve_dir` tries the configured folder, then sibling preferred sizes, then the folder next to the frozen exe.
    - `model_dir`, `model_name`.
    - `preload()` is for the GUI main thread.
    - `_audio(path)` returns float32 mono peak-normalised samples for 16 kHz/16-bit input, otherwise the path.
    - `is_available`.
    - `_load()` is locked and lazy: `WhisperModel(device="cpu", compute_type, local_files_only=True)`.
    - `transcribe(wav)` uses `language` from the culture, the configured beam size, the VAD filter (500/300 ms), `condition_on_previous_text=False`, hotwords and temperature [0, 0.2, 0.4]. It drops segments with `no_speech_prob ≥ 0.8`; confidence is the mean `exp(avg_logprob)`.
- **Internal imports:** `karen.config.KarenConfig`, `karen.voice._powershell`, `karen.voice.recorder`, `karen.voice.stt`.
- **External dependencies:** `faster_whisper` (optional, lazy, CTranslate2), `numpy` (optional), stdlib `wave`.
- **Status:** Implemented. Tested with a fake factory (`test_day8_whisper.py`); real-model tests exist (`:171,180`). README:21 reports it was verified by the user with base.en.
- **Notes:**
  - The module docstring (`:4`) says the default is `base.en`, but the config default is `small.en` (`config.py:236`).
  - CPU only.
  - English-only models are used even though the language comes from the culture.
  - `transcribe` is not locked.
  - `create_stt_engine` returns Whisper for `stt_engine=whisper` even if the model is missing.

## Package karen.automation

### `src/karen/automation/__init__.py` (15 lines)
- **Purpose:** facade that re-exports `ACTIONS`, `APPS`, `ActionError`, `ActionRequest`, `ActionResult`, `DesktopActions`, `default_roots` and `parse_intent`.
- **Internal imports:** `karen.automation.actions`, `karen.automation.intents`.
- **External dependencies:** none.
- **Complete.**

### `src/karen/automation/actions.py` (462 lines)
- **Purpose:** executes allowlisted Windows desktop actions under a path sandbox, the permission policy, user confirmation and auditing.

**Constants**
- `APPS` (8 fixed argv lists) and `APP_ALIASES`.
- `BLOCKED_OPEN_EXTENSIONS` (34).
- `ORGANIZE_CATEGORIES` (7 plus "Other").
- `KNOWN_SITES` (12), `SEARCH_URL`, `NOTES_FOLDER`.
- Limits: `MAX_NOTE` 2000, `MAX_LIST` 500, `MAX_SEARCH_RESULTS` 100, `SEARCH_TIME_BUDGET` 6 s.
- `FOLDER_NAMES`.
- `ACTIONS`: 11 `ActionSpec(name, risk)` entries.

**Classes**
- `ActionError(ValueError)`: an invalid or disallowed request.
- `ActionRequest` (frozen dataclass `action`, `params`): `describe()` returns the human-readable confirmation text.
- `ActionResult` (frozen: `action`, `success`, `message`, `data`, `timestamp`).
- `ActionSpec` (`name`, `risk`).
- `DesktopActions(policy, audit, roots, undo_dir, launcher, opener, browser, url_checker, locker)`. All OS hooks are injectable.
  - `resolve_folder_name(text)`: maps a folder word to a root, otherwise falls back to `validate_path`.
  - `validate_path(raw, must_exist)`: expands vars and `~`, requires an absolute path, `resolve(strict)`, and requires the result to sit inside a root.
  - `run(request, confirm)`: the governance pipeline: allowlist, `_prevalidate`, policy, confirm, audit, then `_do_*`.
  - `_remember`: keeps a history of the last 200 results.
  - `_prevalidate`: per-action validation; runs the URL guardian for websites.
  - `_notes_dir`: `Documents\KAREN Notes`.
  - `_do_open_website`, `_do_web_search`, `_do_take_note`, `_do_lock_screen`, `_do_open_app`, `_do_open_file`, `_do_open_folder`, `_do_list_directory`, `_do_search_files`: the executors.
  - `plan_organize(path)`: dry-run list of moves.
  - `_do_organize_folder`: performs the moves and writes the JSON undo log.
  - `_do_undo_organize`: replays the newest log in reverse.

**Functions**
- `default_roots()`: the user's personal folders plus OneDrive equivalents.
- `normalize_url(raw)`: allows only http(s) URLs whose host contains a dot.
- `_lock_workstation()`: `ctypes` `LockWorkStation`.

**Dependencies**
- Internal: `karen.governance.permissions.PermissionDecision`.
- External (stdlib only): `json`, `os`, `shutil`, `subprocess`, `time`, `webbrowser`, `ctypes`, `urllib.parse`.

**Assessment: complete, with gaps**
- Execution results are not audited, contrary to the docstring (:16).
- The blocked-extension list is a denylist and misses `.py`, `.msc`, `.chm`, macro documents and others.
- Bare executable names are vulnerable to CWD binary planting (:38-45, :165).
- `plan_organize` does not validate destination folders, and the note file is not symlink-checked.
- A corrupt undo log raises an unhandled exception.
- The `policy` DENIED branch for automation is unreachable.
- `history` is mutated from multiple threads without a lock.
- Search is a synchronous `os.walk` limited only by a time budget.

### `src/karen/automation/intents.py` (102 lines)
- **Purpose:** deterministic regex parser that turns user text into a proposed `ActionRequest` (or `None`). It never sees model output.

**Contents**
- `_POLITE` prefix and `_FOLDER` alternation.
- `_PATTERNS`: 12 ordered `(regex, kind)` pairs: lock, note ×2, web_search, website, undo, organize, list, search, open_file, open_folder, open_app.
- `parse_intent(text, resolve_folder=None)`: matches the patterns, restores the original casing for paths and notes, and resolves folders. Unknown app names fall back to `KNOWN_SITES`, otherwise `None`.

**Dependencies**
- Internal: `karen.automation.actions` (`APP_ALIASES`, `APPS`, `FOLDER_NAMES`, `KNOWN_SITES`, `ActionRequest`).
- External: `re`.

**Assessment: complete but brittle**
- The website pattern fires before open_file and open_app, so "open readme.md" opens `https://readme.md` (verified by calling the function).
- The search pattern is greedy: "find me a recipe…" and "look at this" become silent file searches (verified).
- English only, with no confidence scoring.

## Package karen.security

### `src/karen/security/__init__.py` (17 lines)
- **Purpose:** re-exports the URL analyzer API: the four classification constants, `Indicator`, `URLAssessment`, `URLGuardian`, `analyze_url`, `check_reputation` and `extract_urls`.
- **Complete.**

### `src/karen/security/url_analyzer.py` (251 lines)
- **Purpose:** offline, explainable URL risk scoring, with an optional Google Safe Browsing v4 lookup.

**Constants**
- Classifications: `LOW`, `SUSPICIOUS`, `HIGH`, `UNKNOWN`.
- `BRANDS` (23), `POPULAR`, `SHORTENERS` (13), `RISKY_TLDS` (23), `LURE_WORDS` (27), `DANGEROUS_EXT`, `MULTI_PART_SUFFIXES` (8).

**Classes**
- `Indicator` (`code`, `weight`, `explanation`).
- `URLAssessment`: `summary()` renders the human-readable verdict.
- `URLGuardian(policy, audit, reputation_key, reputation_enabled)`:
  - `reputation_available` property.
  - `analyze(url, use_reputation=False)`: offline score, audits the domain only, and runs the gated reputation lookup.

**Functions**
- `_levenshtein`.
- `registered_domain` (naive, no Public Suffix List).
- `_is_ip` (also catches decimal and hex integer hosts).
- `analyze_url(url)`: 18 weighted indicators. Score of 50 or more is High, 20 or more is Suspicious.
- `extract_urls(text)`.
- `check_reputation(url, api_key, timeout)`: POST to the Safe Browsing API with urllib.

**Dependencies**
- Internal: none (policy and audit are duck-typed).
- External (stdlib): `ipaddress`, `json`, `re`, `unicodedata`, `urllib`.

**Assessment: complete as heuristics; high false-positive rate**
- Brand substring matching against the host *and path*.
- `outlook.live.com` and `amazon.in` (both KAREN's own `KNOWN_SITES`) score Suspicious (verified by calling the function).
- Reputation is reachable only from the GUI Security page.
- The decision returned by `policy.evaluate` is ignored.
- Live Safe Browsing is not verified, according to the README.

## Package karen.governance

### `src/karen/governance/__init__.py` (29 lines)
- **Purpose:** re-exports `AuditEvent`, `AuditLogger`, `sanitize_audit_text`, `VALID_*`, `PermissionCheckResult`, `PermissionDecision` and `PermissionPolicy`.
- **Complete.**

### `src/karen/governance/audit.py` (258 lines)
- **Purpose:** SQLite-backed audit trail with secret redaction.

**Constants**
- `VALID_DECISIONS` (3) and `VALID_CATEGORIES` (10).
- Three redaction regexes: key=value, Bearer, and known token prefixes.
- 300-character cap.

**Classes**
- `AuditEvent` (frozen, slots).
- `AuditLogger(db, logger)`:
  - `record_event(category, action, decision, actor, target, reason)`: validates, sanitises, `INSERT`s into `audit_events`, and logs to `karen.governance` without the reason.
  - `get_recent_events(limit, category, decision)`.
  - `count_events(...)`.

**Functions**
- `validate_category`, `validate_decision`, `sanitize_audit_text`, `_utc_now_iso`, `_validate_non_empty_identifier`.

**Dependencies**
- Internal: `karen.memory.database.DatabaseManager`.
- External: `logging`, `re`, `datetime`.

**Assessment: complete for its scope**
- No retention or rotation, no tamper evidence, and no export.
- Redaction misses JSON-quoted keys (`"api_key": "..."`) and URL userinfo.
- Every call opens a DB session, which costs one write per policy evaluation.

### `src/karen/governance/permissions.py` (128 lines)
- **Purpose:** declarative permission evaluator. Every evaluation is audited, and nothing is executed.

**Contents**
- `PermissionDecision`: string constants.
- `PermissionCheckResult`.
- Rule tables:
  - `_DENIED_RULES` (3).
  - `_CONFIRMATION_CATEGORIES = {"automation"}`.
  - `_CONFIRMATION_ACTIONS` (3).
  - `_ALLOWED_ACTIONS` (17).
- `PermissionPolicy(audit_logger).evaluate(category, action, actor, target, reason)`: evaluation order is deny, then the automation category, then confirm, then allow, then the default `pending_confirmation`.

**Dependencies**
- Internal: `karen.governance.audit`.
- External: none.

**Assessment: complete but advisory**
- Hard-coded with no user configuration.
- 9 of the 23 rule keys (3 deny, 3 confirm, 17 allow) are never evaluated anywhere in `src/` (`config.expose_credentials`, `security.export_secrets`, `system.disable_audit`, `security.remediate`, `system.execute_command`, `config.read`, `productivity.read`, `security.scan_readonly`, `system.initialize_database`).
- The automation reason text ("not yet active") is stale.
- Callers may ignore the decision.

## Package karen.documents

### `src/karen/documents/__init__.py` (221 lines)
- **Purpose:** load local documents (text, PDF, DOCX), chunk them, run keyword retrieval, and summarise or answer questions with the AI provider.

**Constants**
- `TEXT_EXTENSIONS` (12) and `SUPPORTED_EXTENSIONS` (plus `.pdf` and `.docx`).
- Limits: 25 MiB file, 300 PDF pages, 2 M characters.

**Classes**
- `DocumentError(ValueError)`.
- `Document` (`path`, `kind`, `text`, `pages`, `truncated`; properties `name`, `word_count`).
- `DocumentAssistant(provider, context_chars=7000, policy)`:
  - `_audit` evaluates `documents.extract` and ignores the result.
  - `_ask` builds the system prompt plus a `<document name=…>` wrapper, always streamed.
  - `summarize(doc, on_token)`.
  - `answer(doc, question, on_token)`.

**Functions**
- `_read_pdf`: pypdf with an empty-password decrypt attempt.
- `_read_docx`: zipfile plus ElementTree, with a windowed DOCTYPE/ENTITY rejection.
- `load_document(path)`.
- `chunk_text(text, size=1500, overlap=150)`.
- `select_relevant(chunks, question, budget_chars)`: keyword-overlap scoring.

**Dependencies**
- Internal: `karen.ai.provider` (`AIProvider`, `ChatMessage`).
- External: `pypdf` (lazy import, optional), `zipfile`, `xml.etree`.

**Assessment: complete for basic use**
- No OCR and no semantic retrieval.
- The wrapper is not escaped, so `</document>` can break out of it.
- The DOCTYPE check is bypassable by padding; protection then relies on expat.
- `load_document` has no path sandbox and is called on the GUI thread (`ui/main_window.py:1125`).
- Loading is not audited.

## Package karen.productivity

### `src/karen/productivity/__init__.py` (87 lines)
- **Purpose:** `ProductivityService`, the governed facade over the task and reminder stores.

**`ProductivityService(db, policy)`**
- `_require(action, target)`: evaluates `productivity.write` and raises if the decision is not allowed.
- Task methods: `add_task`, `update_task`, `complete_task`, `delete_task`, `list_tasks`.
- Reminder methods: `add_reminder` (accepts natural-language time), `delete_reminder`, `snooze_reminder`, `pop_due_reminders` (marks reminders fired; not governed), `list_reminders`.
- `briefing(name, now)`.

**Dependencies**
- Internal: `karen.governance.permissions`, `karen.memory.database`, `karen.productivity.tasks`.
- External: none.

**Assessment: complete**
- Governance is audit-only, because the write permission is always allowed.
- Reads and reminder firing are not audited.

### `src/karen/productivity/tasks.py` (283 lines)
- **Purpose:** SQLite task and reminder storage, natural-language time parsing, and the plain-text daily briefing.

**Constants**
- `PRIORITIES` (low, normal, high), `MAX_TITLE` 200, `MAX_NOTES` 2000.

**Classes**
- `ProductivityError(ValueError)`.
- `Task` and `Reminder` (frozen dataclasses, slots); `Task.is_overdue`.
- `TaskStore(db)`: `add`, `get`, `list(status)` (ordered by status, priority and due date), `update` (with a `"keep"` sentinel for `due_at`), `set_done`, `delete`.
- `ReminderStore(db)`: `add`, `get`, `list(include_done)`, `due(now)`, `mark_fired`, `snooze(minutes 1..1440)`, `delete`.

**Functions**
- `_now_utc`, `_iso` (naive input is treated as local time, stored as UTC ISO), `_parse_iso`, `_clean` (collapses whitespace, strips control characters, enforces length).
- `parse_when(text, now)`: accepts "in N unit", "[today|tomorrow] [at] H[:MM][am|pm]" and ISO.
- `daily_briefing(tasks, reminders, name, now)`.

**Dependencies**
- Internal: `karen.memory.database`.
- External: `re`, `datetime`.

**Assessment: complete**
- Bug: "today 8am" said after 8 am is not rolled forward, so the reminder fires immediately (:236-239).
- No recurrence and no time-zone selection.
- Due reminders are found by lexicographic comparison of ISO strings, which is fine because all values are normalised to UTC.
- `snooze` does not check that the reminder exists before its UPDATE.

## Module karen.commands

### `src/karen/commands.py` (107 lines)
- **Purpose:** local command router. It handles user text before the AI sees it: time and date, reminders, tasks, briefing, URL checks and desktop intents.

**Contents**
- `CommandReply` (`kind`, `text`, `data`).
- Regexes: `_REMIND_RE`, `_ADD_TASK_RE`, `_LIST_TASKS_RE`, `_BRIEFING_RE`, `_TIME_RE`, `_DATE_RE`, `_URL_INTENT_RE`.
- `_format_action(result)`: lists up to 15 items.
- `route_command(app, text, confirm)`: tries 10 ordered routes and returns `None` to fall through to the AI.

**Dependencies**
- Internal: `karen.automation` (`ActionRequest`, `parse_intent`), `karen.productivity.ProductivityError`, `karen.security.extract_urls`.
- External: `re`, `dataclasses`.

**Assessment: complete**
- English-only regexes.
- Any message containing a URL plus a word such as "check" or "safe" (even inside the URL path) goes to the guardian instead of being opened or sent to the AI.
- Productivity writes happen without confirmation (by design).
- Uses `app` duck-typing: `.productivity`, `.guardian`, `.actions`, `.config`.

## Module karen.autostart

### `src/karen/autostart.py` (66 lines)
- **Purpose:** per-user autostart through the `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` value `KAREN`.

**Contents**
- `RUN_KEY`, `VALUE_NAME`.
- `launch_command(home, minimized)`: frozen exe, or `pythonw -m karen.ui --minimized --home "<home>"`.
- `quit_command(home)`: the `--quit` command line; unused within my scope.
- `AutoStart(registry=None)` (injectable winreg):
  - `command()`, `is_enabled()`.
  - `enable(command)`: writes `REG_SZ`.
  - `disable()`: ignores a missing key.

**Dependencies**
- Internal: none.
- External: `winreg` (lazy import), `sys`, `pathlib`.

**Assessment: complete**
- `disable()` catches only `FileNotFoundError`; other `OSError`s surface to the caller, which handles them (`ui/main_window.py:1456`).

## Module karen.ui.instance

### `src/karen/ui/instance.py` (77 lines)
- **Purpose:** single-instance guard and remote "show"/"quit" over a per-user named pipe (QLocalServer).

**Contents**
- `COMMANDS = ("show", "quit")`.
- `server_name()`: `"KAREN-assistant-<alnum username>"`.
- `send_command(command, name, timeout_ms=1500)`: returns `True` if a running instance accepted the connection.
- `InstanceServer(QObject)` with a `command` Signal:
  - `listen()`: retries after `removeServer`.
  - `_accept()` / `read()`: allowlists the first 4 tokens and acknowledges with `ok\n`.
  - `close()`.

**Dependencies**
- Internal: none.
- External: `PySide6.QtCore`, `PySide6.QtNetwork`, `getpass`.

**Assessment: complete**
- No message framing.
- A listen failure only logs a warning in `ui/__main__.py`, so `--quit` then fails silently.
- Any same-user process can send commands (UserAccessOption ACL).
- The startup race between two instances was not verified.

