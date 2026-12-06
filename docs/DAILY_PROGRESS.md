# KAREN Daily Progress Log

## Day 1 — Environment, Foundation, Configuration & Documentation

### Environment Inspection Findings
- **OS:** Microsoft Windows 11 Home Single Language, Version `10.0.26300`, Build `26300` (DisplayVersion `26H2`).
- **Python:** Python `3.11.5` installed at `C:\Program Files\Python311\python.exe` (`py` launcher not present).
- **pip:** Global/user `pip 26.1.2` via `python -m pip`.
- **Git:** `git version 2.49.0.windows.1`.
- **Ollama:** Not installed / not found on `PATH` or default install paths; no local models available yet.
- **Disk Space:** `283.73 GB` free on `C:` (`583.98 GB` used).
- **Initial Workspace State:** Empty directory (`0` existing files).

### Completed Today
- Created project-specific Python 3.11 virtual environment `.venv` and upgraded `.venv` `pip` from `23.2.1` to `26.3`.
- Added `.gitignore` and `.env.example` (no real credentials).
- Created modular `src/karen/` architecture covering UI, voice, AI/routing, persistent memory, Windows automation, cybersecurity analysis, document intelligence, productivity, and governance/audit logging.
- Implemented centralized configuration module `src/karen/config.py` with Day 1 defaults (`assistant_name=KAREN`, `personality=balanced`, `preferred_voice=female`, `activation_mode=both`, `wake_word=Hey KAREN`, `ai_mode=auto`) plus local model, database, and logging settings.
- Added CLI inspection entry point `src/karen/__main__.py` and `pyproject.toml`.
- Created `README.md`, `docs/ARCHITECTURE.md`, `docs/DEVELOPMENT_ROADMAP.md`, and `docs/DAILY_PROGRESS.md`.
- Added and ran `tests/test_day1_environment.py`.

### Notes & Constraints Honored
- No large AI models downloaded today.
- No heavy third-party dependencies installed today.
- `preferred_voice=female` and `wake_word=Hey KAREN` are recorded as configuration preferences only; voice modules are not yet implemented.

### Next (Day 2 Preparation)
- Decide whether to install Ollama before Day 4–5 local AI integration.
- Initialize Git repository (`git init`) and make the Day 1 baseline commit if desired.
- Begin Day 2 work on persistent SQLite memory (`karen.memory`) and governance/audit logging (`karen.governance`).


## Day 2 — SQLite Memory Foundation, Conversation Persistence & Governance/Audit Logging

### Completed Today
- **SQLite Database Foundation (`src/karen/memory/database.py`):**
  - Implemented `DatabaseManager` with `DatabaseManager.from_config(...)` integration, configurable relative database paths (default `data/karen.db`), automatic `data/` directory and schema initialization, `PRAGMA foreign_keys = ON`, `WAL` journaling for file DBs, transactional `session()` rollback/cleanup, `:memory:` support, and `DatabaseError` error wrapping.
- **Conversation Memory (`src/karen/memory/conversations.py` & `src/karen/memory/__init__.py`):**
  - Created `conversations` and `messages` tables supporting `system`, `user`, and `assistant` roles and UTC ISO-8601 timestamps.
  - Implemented `ConversationMemory` and functions `create_conversation`, `get_conversation`, `save_message`, `get_conversation_history`, `get_recent_conversations`, and `delete_conversation` with strict validation and cascade delete.
- **Governance & Audit Foundation (`src/karen/governance/audit.py`, `permissions.py`, `__init__.py`):**
  - Created `audit_events` table and `AuditLogger` to record categorized actions, timestamps, and permission decisions (`allowed`, `denied`, `pending_confirmation`).
  - Implemented `sanitize_audit_text()` to redact API keys, passwords, Bearer tokens, and secret prefixes before persistence; raw message contents are never logged.
  - Implemented `PermissionPolicy.evaluate()` for declarative permission checks and automatic audit logging without executing desktop actions.
- **Tests & Verification:**
  - Added `tests/test_day2_memory.py` (7 test methods) and `tests/test_day2_governance.py` (4 test methods) using isolated temporary databases.
  - Updated `README.md`, `docs/ARCHITECTURE.md`, and `docs/DAILY_PROGRESS.md`.

### Remaining / Deferred Work
- Voice recognition, female TTS, LLM integration, and desktop automation remain unimplemented (per Day 2 boundaries).
- Preferences/semantic memory tables and schema migrations are planned for upcoming milestones.
- Local Ollama installation and model selection remain pending before Day 4–5 AI integration.

### Next (Day 3 Preparation)
- Build core assistant service/session orchestration tying `KarenConfig`, `ConversationMemory`, and `PermissionPolicy` together cleanly.
- Add schema versioning/migration tracking to `DatabaseManager` and prepare user-preference storage.
- Prepare Ollama installation and connectivity check ahead of AI router development.

## Day 3 — Schema Versioning, User Preferences & Assistant Session Coordinator

### Completed Today
- **Schema Migration Engine (`src/karen/memory/migrations.py`):** `schema_migrations` table, `migrate()`, `get_schema_version()`, `get_migration_history()`, `MigrationError`; V1 stamps Day 2 databases, V2 adds `user_preferences`.
- **User Preferences (`src/karen/memory/preferences.py`):** `user_preferences` table, full CRUD (`set_preference`, `get_preference`, `get_preference_record`, `delete_preference`, `get_all_preferences`, `seed_defaults`), key/value validation, `PreferenceStore` facade; default preferences seeded on startup.
- **Updated `src/karen/memory/__init__.py`:** Exports all new migration and preference symbols.
- **AssistantSession Coordinator (`src/karen/session.py`):** `AssistantSession.create()` factory, 8-step `process_message()` workflow, `ResponseContext` dataclass, `set_preference` / `get_preference` helpers, context manager support, `session_start` / `session_end` audit events, and `SessionError`.
- **Tests:** `tests/test_day3_migrations_prefs.py` (22 tests) + `tests/test_day3_session.py` (17 tests). All 56 tests (Day 1 + Day 2 + Day 3) passing.
- **Documentation:** Updated `README.md`, `docs/ARCHITECTURE.md`, `docs/DAILY_PROGRESS.md`; generated `docs/KAREN_Day3_Final_Audit_Report.pdf`.

### Notes & Constraints Honored
- No voice recognition, TTS, LLM integration, or desktop automation implemented.
- No new third-party packages installed.
- All tests used isolated `tempfile.TemporaryDirectory()` databases; `data/karen.db` not touched.
- No commit or push performed without user approval.

### Remaining / Deferred Work
- Real AI response generation (Day 4-5: Ollama integration + hybrid AI router).
- Voice pipeline: STT, female TTS, `"Hey KAREN"` wake-word detector.
- Windows desktop automation (`karen.automation`) with governance gating.

### Next (Day 4 Preparation)
- Install and verify Ollama; select and test local model (e.g., `llama3.1:8b`).
- Implement `karen.ai` local adapter, cloud adapter, and `auto`/`local`/`cloud` router.
- Wire AI router output into `AssistantSession.process_message()` as a real `ai_response`.

## Day 4 — Microphone Input & Audio Recording Subsystem

### Completed Today
- **Dependency Installation:** Installed `sounddevice 0.5.6` (`cffi 2.1.1`, `pycparser 3.12`) inside `.venv` without unnecessary dependencies (uses `RawInputStream` + stdlib `wave`, no `numpy` required).
- **Audio Configuration (`src/karen/config.py`, `.env.example`, `src/karen/__main__.py`):** Added validated `AudioConfig` dataclass to `KarenConfig` (`input_device`, `sample_rate=16000`, `channels=1`, `sample_width_bytes=2`, `default_duration_seconds=5.0`, `max_duration_seconds=30.0`, `output_dir=data/recordings`).
- **Microphone Detection (`src/karen/voice/microphone.py`):** Implemented device discovery, default device identification, selection by ID/name, format validation, and `format_device_table()`.
- **Audio Recording (`src/karen/voice/recorder.py` & `src/karen/voice/__init__.py`):** Implemented `AudioRecorder` requiring explicit user consent (`explicit_user_consent=True`), bounded duration cutoff, WAV writing, `validate_wav_file()`, and `cleanup_recording()`.
- **Testing:** Added `tests/test_day4_audio.py` (10 automated tests using a mock audio backend) and `tests/manual_microphone_test.py` (interactive Windows 11 hardware test).
- **Independent QA Audit & Hardening:** Verified Python `3.11.5` `.venv` isolation (zero global `sounddevice` install), `21/21` module imports, `29/29` file syntax checks, `66/66` passing unit tests (`0` failed, `0` skipped), and Windows 11 live microphone hardware capture (`Microsoft Sound Mapper - Input`: `1.98` seconds, `31,616` frames, `63,276` bytes, temporary WAV cleanup succeeded; speech-to-text was not tested). Hardened `AudioRecorder` to stop the stream immediately on duration timer expiry, always close handles in `finally`, and set `status="error"` on `AudioValidationError`.

### Notes & Constraints Honored
- No speech-to-text, female TTS synthesis, wake-word detection, or AI model downloads performed.
- No silent or background microphone activation; automated tests use mocks only and never record private audio.
- No Git commit or push performed without user approval.

### Remaining / Deferred Work
- Speech-to-text (STT) transcription pipeline and female TTS synthesis (Days 8–11).
- `"Hey KAREN"` wake-word detection (Days 8–11).
- Local AI (Ollama) and hybrid AI router integration (Day 5+).

### Next (Day 5 Preparation)
- Install/verify Ollama and implement `karen.ai` local/cloud adapters and router, or connect Day 4 WAV capture to STT/AI pipeline per roadmap.

## Day 5 — Local AI Integration (Ollama)

### Implemented
- `src/karen/ai/`: `errors.py`, `provider.py` (AIProvider ABC, ChatMessage, AIResponse), `ollama.py` (stdlib-only Ollama client: availability, model check, chat, timeouts, error mapping, close), `prompts.py` (personality-aware system prompt).
- `AssistantSession` accepts optional `ai=`; with a provider, the model is called BEFORE saving, so failures leave no orphan user message (and a conversation created for a failed turn is removed). Without a provider, Day 3 behavior is unchanged.
- `src/karen/chat.py` (`python -m karen.chat`) interactive terminal assistant; `tools/check_ollama.ps1` read-only hardware/Ollama inspection.
- No new dependencies. No models downloaded.

### Test results (sandbox: Linux, Python 3.12 — NOT the Windows 3.11 venv)
- 83 passed; 2 failed (`test_python_version_is_3_11`, `test_running_inside_project_venv`) only because the sandbox is not the project venv. Day 5 adds 19 tests using a fake local HTTP server (no real model).
- **Live Ollama inference: NOT yet verified.** Must be run on the Windows laptop.

- **Update (Day 6):** live Ollama inference has now been verified on the Windows laptop with `llama3.2:3b` (the default `llama3.1:8b` is not installed; `.env` now sets `KAREN_OLLAMA_MODEL=llama3.2:3b`). The Windows 3.11 venv runs all Day 1–5 tests green (85/85).

## Day 6 — AI Orchestration, Prompt Management & Conversation Intelligence — COMPLETE

### Completed
- **New modules:** `src/karen/ai/orchestrator.py` (`AIOrchestrator`), `src/karen/ai/context.py` (`ContextBuilder`, `ContextWindow`), `src/karen/ai/models.py` (`AIResult`, `AIErrorKind`, safe user-facing messages).
- **Prompt management:** `src/karen/ai/prompts.py` rewritten as `PromptManager` + configurable `PromptTemplates`; identity, personality, response and safety instructions centralized; user-input validation/cleaning; `build_system_prompt()` kept.
- **Memory:** `save_exchange()` / `ConversationMemory.save_exchange()` persist user + assistant messages atomically.
- **Errors:** `AIEmptyResponseError` (subclass of `AIResponseError`, raised by `OllamaProvider` on blank replies).
- **Session:** AI turns delegated to the orchestrator; new `ai.generate` permission evaluated and audited; `ResponseContext.ai_result`; `SessionError.result`; history limit from config.
- **Config:** `ConversationConfig` (`KAREN_MAX_HISTORY_MESSAGES`, `KAREN_MAX_CONTEXT_CHARS`, `KAREN_MAX_USER_MESSAGE_CHARS`, `KAREN_MAX_RESPONSE_CHARS`, `KAREN_USER_PROFILE`, `KAREN_SYSTEM_PROMPT_EXTRA`); `.env.example` updated.
- **CLI:** `python -m karen.chat` supports `--conversation ID`, `/history`, `/id`, `/help`, suggests an installed model when the configured one is missing, keeps logs out of the console.
- **Tests:** `tests/test_day6_orchestration.py` (44 tests) + `tests/manual_ai_conversation_test.py` (real-model verification).

### Results (Windows 11, Python 3.11.5, project .venv)
- `pytest`: **129 passed** (85 Day 1–5 regression + 44 Day 6), 0 failed, 0 skipped. `unittest discover`: 129 OK. `compileall` OK; 29/29 `karen` modules import.
- Manual real-model run (`llama3.2:3b`): 9/9 checks passed — context carried between turns, conversation continued after closing and reopening the session, SQLite `integrity_check` ok.

### Not done / deferred
- Cloud providers and the `auto`/`local`/`cloud` router; semantic long-term memory; streaming replies; voice pipeline.

## Day 7 — End-to-End Text Assistant Loop — COMPLETE

Scope chosen from the roadmap ("Days 6–7: end-to-end text assistant loop with persistent memory and governance checks"); cloud routing stays in Phase 3 as documented.

### Completed
- **Streaming replies:** `AIProvider.generate_stream` (default fallback), native NDJSON streaming in `OllamaProvider`, `on_token` support in `AIOrchestrator` and `AssistantSession`; control characters stripped from streamed chunks; persistence only after a complete reply.
- **Conversation management:** `list_conversations`, `open_conversation`, `rename_conversation`, `delete_conversation(confirmed=)` on `AssistantSession`, all permission-checked and audited; memory helpers `rename_conversation`, `count_messages`; new `memory.rename_conversation` permission.
- **Automatic titles** from the first message.
- **Health check:** `src/karen/doctor.py`, `python -m karen --doctor` (read-only).
- **Chat CLI:** `ChatApp` with `/list`, `/open`, `/rename`, `/delete` (typed confirmation), `/stream`, `--no-stream`.
- **Prompt:** user profile used only when relevant.
- **Tools:** shared stdlib PDF writer `tools/report_pdf.py`; `tools/generate_day7_report.py`.
- **Tests:** `tests/test_day7_assistant_loop.py` (35) and `tests/manual_day7_live_test.py`.

### Results (Windows 11, Python 3.11.5, .venv)
- `pytest`: **164 passed** (129 Day 1–6 + 35 Day 7), 0 failed. `unittest discover`: 164 OK. `compileall` OK; 30/30 modules import.
- Live (`llama3.2:3b`): Day 7 script 10/10 checks (27 streamed chunks, context recalled "Python", list/rename/delete, integrity ok); Day 6 script re-run 9/9; real CLI session with streaming, rename, list, delete+confirm, open — exit 0; log file contained no message text.
- `python -m karen --doctor` on this laptop: READY, 11/11 OK.

## Day 8 — Offline Voice: Female TTS & Speech-to-Text — COMPLETE

Scope chosen from the roadmap (Days 8–11 voice pipeline). Built-in Windows engines were used so **no models or packages were downloaded**: Microsoft Zira Desktop (female, en-US) for speech output and the Windows en-US desktop dictation recognizer for speech input.

### Completed
- `src/karen/voice/_powershell.py` (safe constant-script runner, data over stdin), `tts.py` (`WindowsTTS`, `prepare_speech_text`), `stt.py` (`WindowsSTT`, `Transcription`), `pipeline.py` (`VoicePipeline`, `VoiceError`).
- `SpeechConfig` + 8 `KAREN_*` settings; `.env.example` updated.
- Governance: `voice.record_audio`, `voice.transcribe`, `voice.speak`; consent-less recording refused + audited; audit holds no transcripts.
- Chat: `/voice [s]`, `/speak on|off`, `/voices`, `--speak`; "Heard: …" confirmation before sending.
- Doctor: TTS / recognizer / microphone checks (`python -m karen --doctor` → 14/14 OK on this laptop).
- Tests: `tests/test_day8_voice.py` (35, incl. 2 real-engine Windows tests) and `tests/manual_day8_voice_test.py`.

### Results (Windows 11, Python 3.11.5, .venv)
- `pytest`: **199 passed** (164 Day 1–7 + 35 Day 8), 0 failed, 0 skipped. `unittest discover`: 199 OK. `compileall` OK; 34/34 modules import.
- Real voice chain (Zira-spoken question → Windows STT → llama3.2:3b → Zira reply WAV): 9/9 checks; turn 2 "What did I just ask you about" → "You asked me to tell you a fun fact about computers."
- Not verified by me: live microphone + speakers (`--live` mode) — needs the user to speak.

### Known limitation
- The built-in recognizer is only moderately accurate (it hears "Karen" as "care and", confidence ~0.55–0.68). A Whisper-based `STTEngine` would be much better but requires downloading a model (needs approval).

### Day 8 follow-up — Whisper speech-to-text (user-approved download)
- Installed `faster-whisper 1.2.1` into `.venv` only (with ctranslate2 4.9.2, onnxruntime 1.32.0, av 18.1.1, tokenizers 0.23.3, huggingface_hub 2.6.0, numpy 2.4.6 and their dependencies; the unusual `httpx2`/`httpcore2` names were checked — required by the official `huggingface_hub`, maintained under the pydantic GitHub org). Downloaded model `base.en` (141 MB) to `models/whisper/base.en`.
- Added `WhisperSTT`, `create_stt_engine`, `KAREN_STT_ENGINE` / `KAREN_WHISPER_*` settings, doctor reporting, `tests/test_day8_whisper.py` (12 tests, 2 with the real model).
- Accuracy on identical Zira-spoken phrases: Windows "Hello **care and and** you tell me…", "**Take care and** what did I…", "**Brea mind** me to submit…" vs Whisper exact on all three (0.6–1.1 s each, CPU).
- Results: `pytest` **211 passed**, 0 failed; doctor READY 14/14 (Speech recognition: Whisper); real voice chain 9/9 with transcripts now exact (confidence 0.72 / 0.83).

### Day 8 live hardware verification (performed by the user, 2026-12-05)
- `python -m karen.chat --speak`, two `/voice` push-to-talk turns on the laptop microphone, Whisper STT:
  - heard "Hey, hello Karen" (confidence 0.60) → KAREN replied in the same conversation;
  - heard "Hey Karen, how are you?" (confidence 0.82) → KAREN replied with context.
- Both transcripts correct (including the name "Karen"); no recording, transcription or speech errors were reported. User confirmed the replies were heard aloud in the female voice (Zira). Day 8 hardware verification complete.

## Day 9 — Hands-Free Conversation — COMPLETE

Scope from the user's live Day 8 test (fixed 5 s window, many key presses, waiting for the whole answer) and the
roadmap (Days 8–11 voice). Wake word deferred to Day 10.

### Completed
- `src/karen/voice/vad.py` — `EndpointDetector`, `VADSettings`, `frame_rms`.
- `AudioRecorder.record_until_silence()` + optional `endpoint` in `start_recording()`.
- `src/karen/voice/speaker.py` — `SentenceSplitter`, `StreamingSpeaker`, `PowerShellSpeechServer`,
  `CallableSpeechBackend`; `TTSEngine.open_stream()` / `WindowsTTS.open_stream()`; `start_powershell`, `encode_line`.
- Pipeline: `listen(until_silence=)`, `needs_confirmation()`, `open_speaker()`.
- Chat: `/voice` stops on pause, auto-send when confident, `/talk` hands-free mode, sentence-by-sentence speech,
  Ctrl+C interrupts speech; `is_stop_phrase()`.
- Config: `KAREN_VAD_SILENCE_SECONDS`, `KAREN_VAD_NO_SPEECH_TIMEOUT`, `KAREN_VOICE_CONFIRM`,
  `KAREN_VOICE_AUTO_SEND_CONFIDENCE`.
- Tests: `tests/test_day9_handsfree.py` (35, incl. 2 real Windows tests) and `tests/manual_day9_handsfree_test.py`.
- Day 8 chat test class now sets `KAREN_VOICE_CONFIRM=always` explicitly (the default changed to `auto`).

### Results (Windows 11, Python 3.11.5, .venv)
- `pytest`: **246 passed** (211 Day 1–8 + 35 Day 9), 0 failed, 0 skipped; `unittest discover` 246 OK;
  `compileall` OK; 37/37 modules import.
- Real-component check (stand-in mic → real recorder + detector → Whisper → llama3.2:3b → persistent Zira at volume 0):
  **11/11**. Turn 1: transcript exact, KAREN began speaking 14.3 s after sending vs 22.6 s for the full reply (cold
  model); turn 2: 3.4 s vs 5.0 s, answer used context ("The Pomodoro Technique was the first tip I mentioned").
  Silent turn → "I didn't hear anything" after 6.1 s. No recordings left behind.
- Bug found by tests and fixed: speaking immediately at a steady level inflated the calibrated noise floor so speech
  was never detected → noise floor capped at RMS 500.
- Not yet verified by the user: `/voice` stop-on-pause and `/talk` with the real microphone.

## Final Sprint — Integration, Testing & Release (v1.0.0) — 2026-12-05

### Starting point (verified)
Days 1–9 implemented; 246 tests passing; no Git repository; hardware is Intel Iris Xe + 15.7 GB RAM (not the GTX 1650/24 GB
assumed in the sprint brief) so everything stays CPU-friendly; only `llama3.2:3b` (no vision) installed.

### Implemented
- Productivity (schema V3 tasks/reminders, natural time parsing, briefing, governed service), URL guardian, document
  intelligence, controlled desktop actions + intent parser, hybrid cloud router (opt-in), local vision interface,
  wake word, command router, `KarenApp`, PySide6 desktop app, CLI integration (`/wake`, local commands), PyInstaller
  build script, `--doctor` speech checks retained, Ollama `num_ctx`/`keep_alive`.
- Dependencies (venv only): PySide6-Essentials 6.12.1, pypdf 7.2.0, PyInstaller 6.22.3 (+ Whisper stack from Day 8).

### Problems found & fixed
- Long documents timed out / were silently truncated → streaming + `num_ctx=8192`.
- URL analyzer false readings (free text scored as a URL, punycode hyphens, assumed-scheme penalty) and a missed
  typosquat (`micros0ft-login`) → fixed and covered by tests.
- GUI: empty/narrow bubbles, `&` mnemonics, clipped buttons, unthemed chat background → fixed from real screenshots.
- Background job finishing after window close → guarded.

### Results
- `pytest`: **293 passed** at sprint end; **305 passed** after the voice-control upgrade (+12), 0 failed, 0 skipped.
- Real GUI with real backend: 9/9 (`tests/manual_gui_check.py`); real CLI with local commands + real AI; real document
  summary (62 s on CPU) and Q&A; see `docs/KAREN_Final_Test_Report.pdf`.

### Post-sprint upgrade — "Hey KAREN" voice control & better speech recognition (user request)
- Downloaded Whisper `small.en` (464 MB, user asked for the most accurate efficient STT). Benchmark (32 utterances,
  David/Zira, rate −2/+3, noise, 12 % volume): small.en **3.1 % WER, 2.3 s/utterance**; base.en 4.2 %, 0.75 s.
  Found and fixed a real defect: the long hotword list made Whisper drop spoken first words ("Search the web…") —
  4/24 (base) and 2/24 (small) → 0/24 with name-only hint.
- Voice-routed commands + spoken yes/no confirmation in GUI hands-free/wake mode and CLI `/talk`, `/wake`.
- New safe actions: open website (URL-guardian gated), web search, take note, lock PC; local time/date answers.
- Packaged app fix: frozen app closed when the Whisper stack was first imported on a worker thread → availability check
  no longer imports the package; model preloaded on the main thread; crash/exit diagnostics in `logs/crash.log`.
- Tests: `tests/test_final_voice_actions.py` (12) added; `test_final_features` intent test updated ("open youtube" is
  now a supported, confirmed action).

### Post-sprint — everyday on/off (user request: start with the PC, manual off for proctored exams)
- `karen.autostart`: per-user Run-key entry (no admin) starting KAREN minimised to the tray; Settings checkbox.
- `karen.ui.instance`: single instance per Windows user over a user-only local pipe; second launch shows the running
  window; `--quit` turns KAREN off (acknowledged protocol; fixed a race where a fast sender's message was lost).
- `⏻ Turn KAREN off` (sidebar + tray) quits completely and audits `system.turn_off`; window ✕ hides to the tray;
  tray menu: Show / Stop listening / Turn off; optional "listen for Hey KAREN at start-up" (consent in Settings).
- Launcher flags: `--minimized`, `--quit`, `--home DIR` (auto-start runs from System32).
- `tools/install_karen.ps1` (run on this laptop): Desktop + Start Menu shortcuts "KAREN" / "Turn off KAREN", auto-start;
  `-Uninstall` reverses everything.
- Verified for real: start minimised from System32 → second launch did not create another instance → `--quit` left 0
  processes in 1.7 s; double-clicking the real Desktop shortcuts: on, then off in 1.5 s.
- Tests: `tests/test_final_startup.py` (7, incl. cross-process show/quit and tray behaviour on the real Windows display).
