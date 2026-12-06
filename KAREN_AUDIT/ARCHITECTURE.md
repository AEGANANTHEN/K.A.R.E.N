# KAREN 1.0 — Application Architecture (audit)

Scope: derived from reading `src/karen/` source (core modules, `memory/`, `ui/` in full; other packages skimmed for their
connections), `KAREN.spec` and `pyproject.toml`. Line references are `path:line` relative to `src/karen/` unless shown
otherwise. "Implemented" means "the code exists and is wired"; nothing here was verified by running the GUI. Statements
from `docs/ARCHITECTURE.md` / `README.md` are only repeated when confirmed in code; contradictions are listed in §9.

---

## 1. Layers and the composition root

### 1.1 Layer view (as implemented)

```text
 Presentation    karen.ui (PySide6 MainWindow, JobRunner, tray, single-instance pipe)     karen.chat (terminal ChatApp)
                 karen.ui.__main__ / karen.gui (entry)                                    karen.__main__ / karen.doctor
        |                                   |
 Composition     karen.app.KarenApp  ------ builds everything below on ONE DatabaseManager / PermissionPolicy / AuditLogger
        |
 Routing         karen.commands.route_command  (regex/intent router; runs BEFORE any AI call)
        |
 Application     karen.session.AssistantSession (governed turns + conversation management)
 services        karen.productivity.ProductivityService   karen.security.URLGuardian   karen.automation.DesktopActions
                 karen.documents.DocumentAssistant        karen.ai.vision.VisionAnalyzer karen.voice.VoicePipeline (lazy)
        |
 AI              karen.ai.orchestrator.AIOrchestrator -> PromptManager + ContextBuilder -> AIProvider
                 (OllamaProvider | HybridRouter(Ollama, AnthropicProvider))
        |
 Governance      karen.governance.PermissionPolicy (static rule tables) -> AuditLogger (writes audit_events)
        |
 Persistence     karen.memory (DatabaseManager, migrations, ConversationMemory, PreferenceStore)
                 karen.productivity.tasks (TaskStore/ReminderStore use DatabaseManager directly)
        |
 Config          karen.config (frozen dataclasses, .env + os.environ)
```

### 1.2 `KarenApp` (app.py:41-123) — what it builds, in order

`KarenApp.create()` (app.py:72-80): `load_config()` -> `configure_logging(config.logging, enable_file=True)` -> removes
every handler whose type is exactly `logging.StreamHandler` from the `karen` logger (console logging is therefore off
for the GUI even if `KAREN_LOG_CONSOLE=true`; the `FileHandler` subclass survives) -> `cls(config)`.

`KarenApp.__init__` (app.py:42-64):

| Attribute | Built by | Notes |
|---|---|---|
| `config` | arg or `load_config()` | |
| `env` | `{**_parse_env_file(Path(".env")), **os.environ}` | Second parse of `.env` (cwd-relative); used for cloud/guardian/vision/allowed-dirs/wake-on-start keys that are NOT part of `KarenConfig`. |
| `provider` | `karen.ai.cloud.create_provider(config, env=env)` (cloud.py:196-213) | Plain `OllamaProvider` unless `ai_mode=cloud`, or `ai_mode=auto` AND `KAREN_CLOUD_ENABLED` truthy AND `ANTHROPIC_API_KEY` set → `HybridRouter`. No network call at construction. |
| `session` | `AssistantSession.create(config, ai=provider, db=db)` (session.py:168-221) | Opens DB, runs `migrate()`, seeds preferences, writes `session_start` audit event. Builds `ConversationMemory`, `PreferenceStore`, `AuditLogger`, `PermissionPolicy`, `AIOrchestrator`. |
| `provider._audit` | set to `session.audit` if HybridRouter (app.py:51-52) | Private-attribute injection after construction (circular wiring workaround). |
| `productivity` | `session.productivity` (lazy property session.py:263-269) | `ProductivityService(db, policy)`. |
| `guardian` | `URLGuardian(policy, audit, reputation_key=env[KAREN_SAFE_BROWSING_API_KEY], reputation_enabled=env[KAREN_REPUTATION_ENABLED])` | |
| `actions` | `DesktopActions(policy, audit, roots=_roots(), undo_dir=Path("data")/"automation_undo", url_checker=guardian.analyze)` | Roots = user folders (automation/actions.py:84-90) + `KAREN_ALLOWED_DIRS` (`;`-separated). Action history is an in-memory list (actions.py:170, capped at 200, lost on restart). |
| `documents` | `DocumentAssistant(provider, policy=policy)` | Uses the same provider as chat (incl. cloud if routed). |
| `vision` | `VisionAnalyzer(config.local_model.base_url, env[KAREN_VISION_MODEL])` | Ollama vision via HTTP. |
| `voice()` | lazy, app.py:83-95 | `VoicePipeline(session, stt=create_stt_engine(config), tts=WindowsTTS(config))`. Failure cached in `_voice_error` forever (no retry). Not lock-protected. |

Other methods: `ai_status()` (calls `provider.check_model()` → HTTP), `cloud_status()`, `handle_command(text, confirm)` →
`route_command(self, ...)`, `close()` → `session.close()`.

### 1.3 Dependency direction (observed)

Generally top-down (ui → app → session → ai/governance → memory). Violations / back-edges found in imports:

* `karen.config` lazily imports `karen.voice.whisper_stt` to get `DEFAULT_HOTWORDS` (config.py:275-277, used at
  config.py:408). Loading configuration therefore imports the voice package (`karen/voice/__init__.py` pulls in
  microphone, recorder, stt, tts, whisper_stt modules).
* `karen.voice.pipeline` imports `karen.session` (voice depends on the session; the session does not know voice).
* `karen.ui.main_window` lazily imports `karen.chat.is_stop_phrase` (main_window.py:726) — GUI depends on the CLI module.
* `karen.ui.main_window` bypasses `KarenApp`/session façade in many places: calls `app.session.memory.*`,
  `app.session.audit.record_event`, `app.session.policy.evaluate`, `app.productivity.tasks.get` directly.
* `karen.ai.cloud.create_provider` re-reads `.env` itself when `env` is None (cloud.py:202).
* `karen.session` (application layer) imports `karen.ai.prompts.clean_text` for title cleaning.

---

## 2. Entry points

| Command | Target | Behaviour |
|---|---|---|
| `python -m karen` | `karen/__main__.py:42-53` | Prints config summary (`_summary`, lines 17-39). Text is stale: says TTS/wake word "not yet implemented" (lines 22, 24). |
| `python -m karen --doctor` | `__main__.main` → `karen.doctor.main` (doctor.py:199-203) | Read-only checks: Python 3.11, venv, `.env` presence, config parse, cloud key *names* (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`), DB opened `mode=ro` (integrity_check, schema version, counts), log dir writable, Ollama reachable + model, TTS voice, STT engine, default microphone. Exit 1 on any FAIL. |
| console script `karen` | `karen.__main__:main` (pyproject.toml) | **Bug:** `main(argv=None)` parses `[]` (`__main__.py:45`), so `karen --doctor` via the installed script ignores its arguments and always prints the summary. Only `python -m karen --doctor` (which passes `sys.argv[1:]`, line 53) works. |
| `python -m karen.chat` / script `karen-chat` | `chat.py:458-508` | Flags `--conversation ID`, `--no-stream`, `--speak`. |
| `python -m karen.ui` / gui-script `karen-gui` | `ui/__main__.py:45-136` | Flags (`parse_known_args`, unknown args ignored): `--minimized` (start hidden in tray, only if tray available), `--quit` (send `quit` to running instance and exit), `--home DIR` (`os.chdir(DIR)` before anything else). |
| `KAREN.exe` (PyInstaller) | `KAREN.spec` → `src/karen/gui.py` → `karen.ui.__main__.main` | `console=False`, `hiddenimports=['karen.ui.main_window']`, bundles `.env.example`, `faster_whisper` data files, `ctranslate2` DLLs. Whisper model is NOT in the spec; it is found via `WhisperSTT._resolve_dir` next to the exe (whisper_stt.py:61-76) — `tools/build_exe.ps1 -IncludeWhisperModel` presumably copies it (script not audited). |
| Auto-start | `autostart.launch_command` (autostart.py:17-26) | HKCU Run value `KAREN`: frozen → `"KAREN.exe" --minimized`; dev → `"pythonw.exe" -m karen.ui --minimized --home "<cwd>"`. |
| `python -m karen.gui` | gui.py | Same as `karen.ui`. |

---

## 3. Configuration loading and paths

### 3.1 Precedence (config.py:317-433)
1. Process environment (`os.environ`, or the `environ` argument) — highest.
2. `.env` file (default `Path(".env")`, i.e. **relative to the current working directory**), parsed by the stdlib-only
   `_parse_env_file` (config.py:34-51: `KEY=VALUE`, `#` comments, optional matching quotes, no escaping/expansion).
3. Dataclass defaults.

All dataclasses are `frozen=True, slots=True` and validate in `__post_init__` (ValueError on bad values → GUI shows a
"KAREN could not start" box, ui/__main__.py:76-82). Settings changed in the GUI are written to `.env` by
`update_env_file` (main_window.py:94-104) and only apply after restart; `KAREN_WAKE_ON_START` is also patched into
`app.env` live (main_window.py:1473).

Keys read by `KarenConfig`: `KAREN_ASSISTANT_NAME, _PERSONALITY, _PREFERRED_VOICE, _ACTIVATION_MODE, _WAKE_WORD, _AI_MODE,
_LOCAL_PROVIDER, _OLLAMA_BASE_URL, _OLLAMA_MODEL, _LOCAL_AI_TIMEOUT_SECONDS, _OLLAMA_NUM_CTX, _OLLAMA_KEEP_ALIVE, _DB_PATH,
_LOG_LEVEL, _LOG_DIR, _LOG_FILE, _LOG_CONSOLE, _AUDIO_* (6), _MAX_HISTORY_MESSAGES, _MAX_CONTEXT_CHARS,
_MAX_USER_MESSAGE_CHARS, _MAX_RESPONSE_CHARS, _USER_PROFILE, _SYSTEM_PROMPT_EXTRA, _TTS_VOICE, _TTS_RATE, _TTS_VOLUME,
_TTS_MAX_CHARS, _STT_CULTURE, _SPEECH_TIMEOUT_SECONDS, _KEEP_RECORDINGS, _SPEAK_REPLIES, _STT_ENGINE, _WHISPER_MODEL_DIR,
_WHISPER_HOTWORDS, _WHISPER_COMPUTE_TYPE, _WHISPER_BEAM_SIZE, _VAD_SILENCE_SECONDS, _VAD_NO_SPEECH_TIMEOUT, _VOICE_CONFIRM,
_VOICE_AUTO_SEND_CONFIDENCE`.
Keys read outside `KarenConfig` (via `KarenApp.env` / `create_provider`): `KAREN_CLOUD_ENABLED, ANTHROPIC_API_KEY,
KAREN_CLOUD_MODEL, KAREN_SAFE_BROWSING_API_KEY, KAREN_REPUTATION_ENABLED, KAREN_VISION_MODEL, KAREN_ALLOWED_DIRS,
KAREN_WAKE_ON_START`; `ui/__main__` also reads `KAREN_SELFTEST_WAV`, `KAREN_IMPORT_PROBE` from `os.environ`.
`activation_mode`, `wake_word`, `preferred_voice` (except TTS voice selection) and `LocalModelConfig.provider` are
validated but not used to drive behaviour in the files read (wake phrase matching lives in `voice/pipeline.match_wake_word`).

### 3.2 `app_home()` and working-directory semantics (app.py:28-34)
* Frozen (`sys.frozen`): `%LOCALAPPDATA%\KAREN` (fallback `~\KAREN`), created if missing; `ui/__main__` `chdir`s into
  it (line 52) unless `--home` was given, and on first run copies the bundled `.env.example` to `.env` (lines 53-57).
* Dev: returns `Path.cwd()`. `ui/__main__` only changes directory when `--home` is passed. **Every data path is
  cwd-relative** (`.env`, `data/karen.db`, `data/recordings`, `data/automation_undo`, `logs/karen.log`,
  `logs/crash.log`, `models/whisper/...`), so launching `python -m karen.ui` from another folder silently creates a new,
  empty database and log folder there. `DatabaseManager.from_config` is called without `base_dir` (session.py:192).

---

## 4. Startup sequence

### 4.1 GUI (`python -m karen.ui`, `KAREN.exe`)
1. `ui/__main__.main()` imports `karen.app.app_home` (this imports `karen.app` → `karen.ai.cloud`, `automation`,
   `commands`, `config`, `documents`, `memory`, `security`, `session` modules — all at import time, no I/O).
2. `_parse_args` → `--minimized/--quit/--home` (lines 35-42).
3. `chdir(--home)` or, if frozen, `chdir(app_home())`; frozen first-run `.env` copy (lines 49-57).
4. Import PySide6; create `QApplication([argv0])`, name "KAREN" (lines 59-64).
5. Single instance (`ui/instance.py`): `--quit` → `send_command("quit")`, return 0. Otherwise `send_command("show")` —
   if a running instance answers on the per-user `QLocalServer` pipe `KAREN-assistant-<user>`, it raises its window and
   this process exits 0 (lines 65-69). Connect timeout 1.5 s.
6. `_install_diagnostics()` (lines 12-26): opens `logs/crash.log` (append, line-buffered, never closed), redirects
   `sys.stderr/stdout` if None (windowed exe), `faulthandler.enable`, custom `sys.excepthook` (writes traceback only —
   does not exit or show UI).
7. `setQuitOnLastWindowClosed(False)`.
8. `KarenApp.create()` (§1.2): config load → logging (file `logs/karen.log`) → `.env` parse → provider → DB open +
   `migrate()` (V1..V3) → `seed_defaults()` (6 preference rows if missing) → `session_start` audit row → guardian,
   desktop actions, documents, vision. Any exception → `QMessageBox.critical` and exit 1.
9. `AutoStart()` (winreg) if `os.name == "nt"`.
10. `MainWindow(app, background=True, autostart=...)` constructor (main_window.py:202-259):
    `JobRunner()` (global `QThreadPool`) → stylesheet → sidebar, status bar (calls `app.cloud_status()`), 7 pages built
    eagerly (chat, tasks, docs, security, desktop, memory, settings). Docs page schedules `refresh_vision_status` at
    +300 ms (worker job, HTTP). Settings page reads autostart registry value. → `_setup_tray()` (only if
    `QSystemTrayIcon.isSystemTrayAvailable()`) → `reminder_timer` QTimer 15 000 ms → `refresh_conversations()` (GUI
    thread, 1 + 50 DB connections, see §7) → `refresh_tasks()` (GUI thread) → greeting bubble → `refresh_status()`
    (worker job: `app.ai_status()` → Ollama `/api/tags` HTTP) → `QTimer.singleShot(800, warm_up_speech)`.
11. Back in `main`: no tray → `background=False`, quit on last window close. `InstanceServer.listen()` (removes a stale
    pipe and retries once on failure). `--minimized` with tray → stays hidden; else `window.show()`.
12. `QTimer.singleShot(3000, window.start_wake_if_configured)`.
13. Optional diagnostics: `KAREN_SELFTEST_WAV` (+6 s, transcribes a WAV on a worker), `KAREN_IMPORT_PROBE` (imports
    heavy modules one by one every 1.5 s).
14. `qapp.exec()`; `finally: app.close()`.

Timers after the event loop starts:
* +300 ms `refresh_vision_status` (worker).
* +800 ms `warm_up_speech` (main_window.py:261-286) **on the GUI thread**: `app.voice()` constructs `VoicePipeline`
  (`create_stt_engine` → `WhisperSTT` if model+package present, else `WindowsSTT`; `WindowsTTS`), then
  `stt.preload()` loads the faster-whisper model synchronously (comment: loading on a worker thread crashed the
  PyInstaller build). UI is frozen for the load (seconds). Then `_load_voices()` (worker: PowerShell `list_voices`).
* +3000 ms `start_wake_if_configured` (main_window.py:1477-1485): if `KAREN_WAKE_ON_START` truthy, sets `_auto_wake`
  (skips the consent dialog) and ticks the wake checkbox → `toggle_wake(True)` → `_run_voice_loop(wake=True)` (worker
  job that runs until stopped). Tray balloon shown.
* every 15 s `check_reminders` (GUI thread).

### 4.2 CLI chat (`python -m karen.chat`)
`chat.main` (chat.py:458-508): parse args → `load_config()` → `configure_logging(enable_file=True)` and strip console
handlers → `KarenApp(config)` (same wiring, but not `KarenApp.create`) → print `ai_status()` → `provider.check_model()`;
on `AIError` lists installed models and exits 1 → build `ChatApp(session, config, stream, voice_factory=app.voice,
speak_replies, command_handler=lambda text, voice_confirm=None: app.handle_command(text, voice_confirm or confirm))` →
optional `cmd_open(--conversation)` → `productivity.pop_due_reminders()` printed once (reminders are NOT polled during a
CLI session) → `chat.run()` REPL → `finally app.close()`. Everything runs on the main thread except speech worker threads.

### 4.3 `python -m karen` / `--doctor`
No DB writes, no KarenApp. Doctor imports `karen.ai`, `karen.voice` lazily and runs PowerShell (TTS voice) and a
sounddevice query.

---

## 5. Main execution flows

### 5.1 Typed message (GUI) — `MainWindow.send_clicked` → `send_text` (main_window.py:523-564)
1. Ignore if empty or `self.busy`. Add user bubble.
2. `parse_intent(text, resolve_folder=...)` is called **in the GUI** first (line 548) to decide threading:
   * If it is a desktop action whose `ACTIONS[...].risk == "read"` (list_directory, search_files): run
     `app.handle_command(text, confirm=lambda r: False)` in a worker job; result → `_command_done` (note bubble,
     refresh tasks/action history, optional speech of reminder/task/briefing replies).
   * Otherwise: `app.handle_command(text, confirm=self.confirm_action)` **synchronously on the GUI thread**
     (needed because `confirm_action` shows a modal QMessageBox; `organize_folder` first computes the move plan,
     main_window.py:530-544). This includes URL checks, task/reminder writes, and the actual execution of
     open/modify desktop actions (e.g. file moves for organize).
3. `route_command` (commands.py:55-107) order: time → date → reminder (`parse_when`) → "remind me" without time (help
   reply) → add task → list tasks → briefing → URLs (`extract_urls` + intent words, max 3, `guardian.analyze`) →
   `parse_intent` → `DesktopActions.run(request, confirm)`. Returns `CommandReply` or `None`.
4. `None` → `_ai_turn(text, speak=speak_check)` (main_window.py:585-625):
   * GUI thread: busy state, empty assistant bubble, `app.voice().open_speaker()` if speaking (`StreamingSpeaker`
     with a worker thread + PowerShell synthesizer process), capture `cid = self.conversation_id`.
   * Worker job: `session.process_message(text, conversation_id=cid, on_token=...)`; each token → `sig.token.emit`
     (queued to GUI → `bubble.append`) and `speaker.feed(chunk)`; after the reply, `speaker.finish(timeout=speech.timeout*5)`
     blocks the worker while speech plays (`event("speaking")` sets state).
   * `done(ctx)`: replaces bubble text with the cleaned/persisted `ctx.ai_response`, `refresh_conversations()`.
   * `failed(msg)`: delete bubble, error bubble "(nothing was saved; try again)".
5. `AssistantSession.process_message` (session.py:279-412) with a provider:
   * validate non-empty → `get_conversation(id)` or `create_conversation(make_conversation_title(text))` + audit
     `create_conversation` → `_process_with_ai` (session.py:418-495).
   * Three `policy.evaluate` calls (`memory.save_message`, `memory.read`, `ai.generate`), each writing an audit row.
     Denied save/generate → remove the newly created conversation → `SessionError`.
   * `AIOrchestrator.run_turn` (ai/orchestrator.py:216-313): `PromptManager.prepare_user_message` (clean,
     ≤`max_user_message_chars`) → `memory.get_conversation_history(limit=max_history_messages)` → `build_messages`
     (system prompt + `ContextBuilder.build` + user msg) → `provider.generate_stream(messages, safe_token)` (control
     chars stripped per chunk, callback exceptions swallowed) → `process_response` (clean, strip leading "KAREN:",
     truncate to `max_response_chars`) → `memory.save_exchange` (user + assistant rows in one transaction) → `AIResult`.
   * Failure → discard new conversation, audit `system.ai_generate` denied, `SessionError(result=...)`.
   * Success → re-read history, audit `memory.process_turn`, return `ResponseContext` (also reads preferences and
     schema version — neither is used by the GUI).
6. Provider: `OllamaProvider.generate_stream` → `POST /api/chat` `stream:true` NDJSON with `num_ctx`, `keep_alive`
   (ai/ollama.py:134-187) via `urllib` with `timeout_seconds` per socket operation. `HybridRouter._route` (cloud.py:151-161):
   mode `cloud` → Anthropic; `auto` → local, falling back to cloud on `AIConnectionError/AIModelNotFoundError/AITimeoutError`
   (audit `ai.cloud_request`). `AnthropicProvider` has no native streaming; the base-class `generate_stream`
   calls `generate()` and emits the whole reply as one chunk (ai/provider.py:59-67).

### 5.2 Spoken message (GUI)
* **Push-to-talk** (`push_to_talk`, main_window.py:659-685): worker job `pipeline.listen(explicit_user_consent=True,
  until_silence=True)` (sounddevice recording with VAD endpointing, WAV in `data/recordings`, STT, WAV deleted unless
  `KAREN_KEEP_RECORDINGS`). `done`: if `needs_confirmation` (confidence below `KAREN_VOICE_AUTO_SEND_CONFIDENCE` with
  `voice_confirm=auto`, or `always`) → text placed in the input box for manual send; else `send_text(heard.text)` →
  exactly the typed flow of §5.1 (typed-path confirmation dialogs).
* **Hands-free / wake word** (`_run_voice_loop`, main_window.py:725-870): ONE long-running worker job loops until
  `job.stop` is set:
  `wait_for_wake_word(stop)` (wake mode: repeated ≤6 s VAD segments → local STT → `match_wake_word`; segment WAVs
  deleted) or `listen()` → confidence check (spoken re-ask) → stop-phrase check (`chat.is_stop_phrase`) →
  `app.handle_command(text, confirm=voice_confirm)` **on the worker thread**, where `voice_confirm` asks by voice
  (`pipeline.confirm_by_voice`) → local reply spoken via `_speak_blocking` (first line only) — or →
  `pipeline.open_speaker()`, `session.process_message(text, conversation_id=self.conversation_id, on_token)` on the
  worker, `self.conversation_id` written from the worker (line 810), speech `finish()` → loop.
  All UI updates go through `sig.event.emit(kind, payload)` with kinds `mic/state/note/error/user/assistant_start/
  assistant_done/assistant_failed/refresh` handled by `on_event` on the GUI thread (lines 826-851); tokens via
  `sig.token` → `_live_bubble.append`.

### 5.3 CLI
`ChatApp.handle` → `/command` dispatch or `send(text)` (chat.py:351-398): `command_handler(text)` (→ `route_command`
with a `input()`-based `[y/N]` confirm) → local reply printed (and spoken) — else `session.process_message(...,
on_token)` streaming to stdout and `speaker.feed`; `_finish_speaking` waits (Ctrl+C stops speech). `/talk` and `/wake`
run the same loop as the GUI on the main thread (chat.py:226-309); `/wake` passes a `threading.Event` that is never set —
it relies on `KeyboardInterrupt`.

---

## 6. Module relationships (from AST import extraction)

Extracted with an AST script over all 52 `.py` files (top-level imports solid, `..>` = function-level/lazy import).
Package-level graph:

```text
                    karen.ui.__main__ ..> karen.app, karen.ui.instance, karen.ui.main_window, karen.autostart
                    karen.gui ------> karen.ui.__main__
                    karen.ui.main_window --> automation, documents, governance.permissions, productivity, session,
                                             ui.theme, ui.workers        ..> chat, autostart, voice.pipeline
                    karen.chat --------> ai, config, session             ..> app, voice
                    karen.__main__ ----> config                          ..> doctor
                    karen.doctor ------> config                          ..> ai, memory.migrations, voice

karen.app --> ai.cloud, ai.provider, ai.vision, automation, commands, config, documents, memory, security, session
          ..> voice, voice.pipeline
karen.commands --> automation, productivity, security
karen.session  --> ai.models, ai.orchestrator, ai.provider, config, governance.audit, governance.permissions,
                   memory.{conversations,database,migrations,preferences}     ..> ai.prompts, productivity
karen.ai.orchestrator --> ai.{context,errors,models,prompts,provider}, config, memory.{conversations,database}
karen.ai.context --> ai.provider, config, memory.conversations
karen.ai.cloud --> ai.errors, ai.provider, governance.audit     ..> ai.ollama, config
karen.ai.ollama / prompts --> ai.errors, ai.provider, config
karen.ai.vision, karen.security.url_analyzer, karen.ai.provider/models/errors --> (no karen imports)
karen.documents --> ai.provider
karen.automation.actions --> governance.permissions
karen.productivity --> governance.permissions, memory.database
karen.governance.audit --> memory.database ; governance.permissions --> governance.audit
karen.voice.pipeline --> governance.permissions, session (!), voice.*
karen.voice.{recorder,stt,tts,whisper_stt} --> config, voice._powershell/microphone
karen.config ..> voice.whisper_stt  (!)
karen.memory.{conversations,migrations,preferences} --> memory.database ; memory.database ..> config (TYPE_CHECKING)
```

External runtime deps (from imports): stdlib only for config/memory/ai/governance/productivity/security/documents
(except lazy `pypdf`); `PySide6` (ui), `sounddevice` (voice.microphone, lazy), `faster_whisper` + `numpy` (lazy in
whisper_stt), `winreg` (autostart, lazy), PowerShell + .NET `System.Speech` via `subprocess` (voice/_powershell.py).

---

## 7. Background workers, threads and processes

| Mechanism | Where | Runs | Result delivery | Cancellation / shutdown |
|---|---|---|---|---|
| `JobRunner` / `Job(QRunnable)` on `QThreadPool.globalInstance()` | ui/workers.py:24-76 | Every `self.jobs.start(...)` in MainWindow: `refresh_status`, `refresh_vision_status`, `_load_voices`, read-only commands, AI turns, `_speak_text`, push-to-talk, voice loop, document summarize/ask, screenshot analysis, file search, selftest | `JobSignals` (QObject created in the GUI thread inside `Job.__init__`) → `done/failed/token/event` signals; emitted from the pool thread and delivered queued to GUI slots | `Job.stop` (`threading.Event`) — **only `_run_voice_loop` checks it**; AI turns, documents, vision, search ignore it. `stop_all()` + `pool.waitForDone(8000)` in `closeEvent` (main_window.py:1602-1603). Pool size = Qt default (CPU count); the voice loop occupies one thread indefinitely. |
| `QTimer` `reminder_timer` 15 s | main_window.py:249-251 | `check_reminders` on GUI thread (2+N DB connections) | direct | stopped in `closeEvent` |
| `QTimer.singleShot` | main_window.py:259 (800 ms speech warm-up), 978 (task refresh), 1106 (vision status), ui/__main__.py:103/114/129-130 | GUI thread | direct | — |
| `QLocalServer` single-instance pipe | ui/instance.py | GUI thread signals `command` → `bring_to_front`/`turn_off` | Qt signal | parented to window |
| `StreamingSpeaker._worker` `threading.Thread(daemon=True)` | voice/speaker.py:182 | Speaks queued sentences through a backend | none (fields `error`, `spoken`) | `stop()` sets event, aborts backend, `join(5)`; `finish(timeout)` joins. `stop()` is called from the GUI thread (`stop_speaking`, `turn_off`, `closeEvent`) and can block it up to 5 s. |
| `PowerShellSpeechServer` pump `threading.Thread(daemon=True)` + `subprocess.Popen(powershell)` | voice/speaker.py:94-160, voice/_powershell.py:114-136 | One persistent PowerShell synthesizer per reply; stdout acknowledgements pumped into a queue | queue | abort kills the process; per-sentence timeout |
| `subprocess.run(powershell ..., timeout)` | voice/_powershell.py:69-98 | Windows TTS/STT operations, voice listing (`CREATE_NO_WINDOW`) | stdout JSON | timeout → `SpeechTimeoutError` |
| sounddevice `RawInputStream` callback thread + `threading.Timer` duration cutoff + `threading.Lock` | voice/recorder.py:119-121, 228-283 | audio capture, VAD endpoint feeding | stop event | Timer/stop event; stream stopped by the waiting thread |
| `WhisperSTT._lock` | voice/whisper_stt.py:59, 123-124 | guards lazy model load only | — | — |
| `subprocess.Popen(argv, shell=False)` | automation/actions.py:165 | allowlisted app launches (fire-and-forget) | — | not tracked |

### 7.1 Shutdown
`turn_off()` (main_window.py:1568-1582): `stop_listening()` (sets voice job stop event, unticks wake/talk) → stop
speaker → audit `system.turn_off` → `_really_quit=True` → `close()` → `closeEvent` (log, `reminder_timer.stop()`,
speaker stop, `jobs.stop_all()`, `jobs.wait(8000)` **blocking the GUI thread up to 8 s**, hide tray) → `qapp.quit()` →
`exec()` returns → `app.close()` → `session.close()` (audit `session_end`, `provider.close()`, `db.close()`).
Window "X" with tray → `hide()` only. Jobs still running after 8 s (e.g. an Ollama stream, a wake-word segment up to
6 s + STT) are not cancelled; `db.close()` is a no-op for file DBs, so a late worker can still open new connections
while the interpreter shuts down. The wake loop only notices `stop` between segments.

### 7.2 Thread-safety concerns
* **SQLite:** file databases open a *new connection per `session()` call* (memory/database.py:139-163) and close it
  afterwards, so no connection is shared across threads (safe by construction). WAL allows the GUI thread to read while a
  worker writes; writers wait up to `timeout=30 s` (`sqlite3.connect(timeout=...)`, database.py:127-130), which would
  block the GUI thread if contention occurred. `:memory:` mode (tests) reuses one connection created on the first
  calling thread — would raise `ProgrammingError` if used from another thread (`check_same_thread` default).
* `MainWindow.conversation_id` and `MainWindow.speaker` are written from the voice worker (main_window.py:800, 810, 820)
  and read/written on the GUI thread (`new_conversation`, `_ai_turn`, `stop_speaking`) without synchronization.
* `AssistantSession._active_conversation` is mutated by whichever thread runs `process_message`/`open_conversation`.
* `KarenApp.voice()` lazy init is unsynchronized; it is called from the GUI thread (warm-up) and from worker jobs
  (`_load_voices`, selftest), relying on warm-up having run first.
* `HybridRouter.last_provider` mutated per call; providers are shared between the chat job, `refresh_status` job,
  documents and vision jobs concurrently (each request uses its own `urllib` connection).
* Typed desktop actions with risk ≠ read, URL checks, task/reminder writes, `load_document` (pypdf up to 300 pages),
  Security-page `analyze_url` (optional Google Safe Browsing HTTP call when ticked), Desktop-page `run_action`
  (list/organize/undo, file moves) and all `refresh_*` DB loads execute on the GUI thread.
* Busy-state guard is a plain bool (`self.busy`); `check_reminders` can start `_speak_text` jobs concurrently with a
  voice loop only when `not self.busy`.

---

## 8. Data locations

| Item | Dev (cwd-relative) | Frozen |
|---|---|---|
| `.env` | `./.env` | `%LOCALAPPDATA%\KAREN\.env` (seeded from bundled `.env.example`) |
| SQLite DB | `./data/karen.db` (+ `-wal`/`-shm` while open) | `%LOCALAPPDATA%\KAREN\data\karen.db` |
| Recordings (transient) | `./data/recordings` | same under app home |
| Organize undo logs | `./data/automation_undo` | same under app home |
| Logs | `./logs/karen.log`, `./logs/crash.log` (GUI only) | same under app home |
| Whisper model | `./models/whisper/small.en` (fallback sizes) | cwd or next to `KAREN.exe` |
| Notes (`take_note`) | `Documents\KAREN Notes` (per docs; not re-verified line by line) | same |
| Auto-start | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\KAREN` | same |

---

## 9. Documentation claims vs code

| Claim (source) | Code reality |
|---|---|
| Subsystem table: `karen.ai` "cloud router pending", `karen.voice` "wake-word pending" (docs/ARCHITECTURE.md) | Both implemented: `HybridRouter` (ai/cloud.py:113), `wait_for_wake_word` (voice/pipeline.py:249). Table is stale. |
| `app_home()` = "project folder" in dev (docs, Final Sprint table) | `Path.cwd()` (app.py:34); no project-root detection. |
| "Planned Data & Control Flow" diagram (config → governance → AI router → memory/documents/...) | Not the implemented shape: routing happens in `commands.route_command` before AI; AI never calls documents/productivity/automation (no tool use). |
| Day 3: `process_message` saves the user message, then loads history; `ai_response` is a stub | With a provider (always, via KarenApp) the user message is saved only after a successful reply (`save_exchange`); the 8-step path is only reachable with `ai=None`. Default `ai_response` string still says "not yet implemented" (session.py:107). |
| "Strict governance boundary … must pass through centralized permission checks before execution" | Partially: `PermissionPolicy` is a static lookup that writes audit rows; the UI decides confirmation itself. `purge_memory` only rejects `DENIED` and proceeds on `PENDING_CONFIRMATION` after its own dialog (main_window.py:1361-1374). `ai.generate` is always allowed, including cloud. |
| `python -m karen` summary "TTS not yet implemented / detector not yet implemented" (__main__.py:22,24), preferences.py:26-28, config.py docstring, `.env.example` header | Stale: TTS (WindowsTTS) and wake word exist. |
| Doctor "cloud keys" | Checks `OPENAI_API_KEY` / `GEMINI_API_KEY`, which no code uses; only `ANTHROPIC_API_KEY` is consumed. |
| README "Every governed action is recorded … without message contents" | Mostly true; note URL checks record the registered domain (`target=domain:...`, security/url_analyzer.py:238-244) and settings saves record key names. |
| README "305 automated tests pass" | Not verified here (tests not run); `grep "def test_"` over `tests/` finds 312 test functions. |
| Docs: "Whisper model base.en" (Day 8) | Default is `models/whisper/small.en` (config.py:236, 407) with fallback; later doc section agrees. |
| Docs "7 actions … 8 allowlisted apps" (Final Sprint table) | Code has 11 actions (incl. open_website, web_search, take_note, lock_screen) and 8 apps; the later doc paragraph lists the additions. |
