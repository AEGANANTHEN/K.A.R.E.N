# KAREN Architecture

## Design Principles
1. **Local-first, hybrid-capable:** Operate offline with local models when disconnected or privacy-sensitive, and route to cloud models when online and configured (`ai_mode = auto`).
2. **Strict governance boundary:** Side-effecting actions (Windows automation, file modifications, security remediation) must pass through centralized permission checks and audit logging (`karen.governance`) before execution.
3. **Modular `src/` package layout:** Clear domain boundaries under `src/karen/` so UI, voice, AI routing, storage, and capability domains evolve independently and remain testable.
4. **Centralized typed configuration:** `karen.config` loads defaults, optional `.env` overrides, and OS environment variables without scattering magic strings across modules.

## Subsystem Map

| Package | Responsibility | Current Status |
| --- | --- | --- |
| `karen.config` | Typed configuration dataclasses, `.env` loader, logging setup | Implemented & tested (Day 1) |
| `karen.ui` | PySide6 desktop app (chat, voice, tasks, documents, security, desktop, memory/audit, settings), tray | Implemented & verified (final sprint) |
| `karen.voice` | Microphone + WAV recording (Day 4); `WindowsTTS`, `WindowsSTT`, `VoicePipeline` (Day 8) | Implemented & tested (Days 4, 8; wake-word pending) |
| `karen.ai` | Ollama provider (Day 5); `AIOrchestrator`, `PromptManager`, `ContextBuilder`, `AIResult` (Day 6); cloud router pending | Implemented & tested (Days 5-6) |
| `karen.memory` | SQLite `DatabaseManager`, schema migrations, `ConversationMemory`, `PreferenceStore` | Implemented & tested (Days 2-3) |
| `karen.automation` | Allowlisted, sandboxed, confirmed desktop actions + intent parser | Implemented & tested (final sprint) |
| `karen.security` | Offline URL guardian (+ optional Safe Browsing) | Implemented & tested (final sprint) |
| `karen.documents` | PDF/DOCX/text extraction, summary, keyword-retrieval Q&A | Implemented & tested (final sprint) |
| `karen.productivity` | Tasks, reminders, natural time parsing, daily briefing | Implemented & tested (final sprint) |
| `karen.governance` | `PermissionPolicy` & `AuditLogger` with secret redaction | Implemented & tested (Day 2) |
| `karen.session` | `AssistantSession` central coordinator integrating all subsystems | Implemented & tested (Day 3) |

## Planned Data & Control Flow
```text
[Desktop UI / Voice Trigger]
           │
           ▼
    [karen.config] ──► [karen.governance (Permissions & Audit Log)]
           │                         ▲
           ▼                         │
     [karen.ai Router] ◄─────────────┤
      ├── Local (Ollama)             │
      └── Cloud (Optional)           │
           │                         │
           ├──► [karen.memory]       │
           ├──► [karen.documents]    │
           ├──► [karen.productivity] │
           ├──► [karen.security] ────┤
           └──► [karen.automation] ──┘
```

## Day 1 Configuration Architecture
`karen.config.load_config()` merges settings in priority order:
1. Process environment variables (`os.environ`)
2. Local `.env` file (git-ignored)
3. Built-in Day 1 defaults (`assistant_name="KAREN"`, `personality="balanced"`, `preferred_voice="female"`, `activation_mode="both"`, `wake_word="Hey KAREN"`, `ai_mode="auto"`)

## Day 2 Database, Memory & Governance Architecture

### SQLite Database Foundation (`karen.memory.database`)
- `DatabaseManager` binds to `KarenConfig.database.path` (default relative `data/karen.db`, no hardcoded absolute paths) via `DatabaseManager.from_config(...)`.
- Uses transactional `session()` contexts with `PRAGMA foreign_keys = ON`, `WAL` journaling for file-backed DBs, automatic commit/rollback, and guaranteed connection cleanup.
- Wraps SQLite and filesystem errors in `DatabaseError`.

### Database Schema
1. `conversations`: `id` (PK), `title`, `created_at`, `updated_at`
2. `messages`: `id` (PK), `conversation_id` (FK -> `conversations.id` `ON DELETE CASCADE`), `role` (`CHECK (role IN ('system', 'user', 'assistant'))`), `content`, `created_at`
3. `audit_events`: `id` (PK), `timestamp`, `category`, `action`, `decision` (`CHECK (decision IN ('allowed', 'denied', 'pending_confirmation'))`), `actor`, `target`, `reason`
4. Indexes: `idx_messages_conversation_id_id`, `idx_conversations_updated_at`, `idx_audit_events_timestamp`, `idx_audit_events_category_decision`.

### Conversation Memory (`karen.memory.conversations`)
- `ConversationMemory` (and module-level helpers) support creating conversations, saving role-validated messages, retrieving chronological history (with optional `limit`), listing recent conversations ordered by `updated_at DESC`, and deleting conversations with cascade message removal.

### Governance & Audit Logging (`karen.governance`)
- `AuditLogger` records timestamped, categorized events (`system`, `config`, `memory`, `ai`, `voice`, `ui`, `automation`, `security`, `documents`, `productivity`) with decisions (`allowed`, `denied`, `pending_confirmation`) in SQLite `audit_events` and the `karen.governance` logger.
- `sanitize_audit_text()` scrubs API keys, passwords, Bearer tokens, and known secret prefixes to `[REDACTED]` and never logs raw message contents.
- `PermissionPolicy.evaluate()` applies declarative Day 2 rules (fail-safe defaulting unknown or `automation.*` actions to `pending_confirmation`) and records the decision without executing any desktop actions.

## Day 3 — Schema Versioning, User Preferences & Assistant Session Coordinator

### Schema Migration Engine (`karen.memory.migrations`)
- `schema_migrations` table records version and `applied_at` timestamp.
- Pre-Day-3 (Day 2) databases are auto-detected (no `schema_migrations` table present) and stamped at version 1 on first migration run, then upgraded forward.
- `migrate(db)` applies all pending versions in order inside individual transactions; a failed migration raises `MigrationError` and leaves the database at its previous version.
- Currently defined: **V1** (Day 2 baseline stamp), **V2** (adds `user_preferences` table + index).

### User Preferences (`karen.memory.preferences`)
- `user_preferences` table: `key TEXT PRIMARY KEY`, `value TEXT NOT NULL`, `updated_at TEXT NOT NULL`.
- `PreferenceStore` facade wraps `set_preference`, `get_preference`, `get_preference_record`, `delete_preference`, `get_all_preferences`, and `seed_defaults`.
- Keys are validated (alphanumeric + `_`, `-`, `.`; max 64 chars); values are validated (max 1024 chars).
- Day 3 defaults seeded: `assistant_name`, `personality`, `preferred_voice` *(stored preference only; TTS not operational)*, `activation_mode` *(stored preference only; wake-word not operational)*, `wake_word`, `ai_mode`.

### AssistantSession Coordinator (`karen.session`)
- `AssistantSession.create(config, db)` applies migrations, seeds defaults, records `session_start` audit event.
- `process_message(user_input)` executes the 8-step workflow: input validation → create/retrieve conversation → save user message → load history → snapshot preferences → evaluate permissions → record audit events → return `ResponseContext`.
- `ResponseContext` carries: `conversation_id`, `user_message_id`, `history`, `preferences` snapshot, `permission_decision`, `audit_event_ids`, `schema_version`, and `warnings`.
- `ai_response` is a stub placeholder awaiting Day 4-5 AI router integration. No LLM calls, no desktop actions.
- Raw message content is never written to the audit trail.

## Day 4 — Microphone Input & Audio Recording Architecture

### Audio Configuration (`karen.config.AudioConfig`)
- Integrated into `KarenConfig.audio` with environment overrides (`KAREN_AUDIO_INPUT_DEVICE`, `KAREN_AUDIO_SAMPLE_RATE`, `KAREN_AUDIO_CHANNELS`, `KAREN_AUDIO_DEFAULT_DURATION_SECONDS`, `KAREN_AUDIO_MAX_DURATION_SECONDS`, `KAREN_AUDIO_OUTPUT_DIR`).
- Defaults: system default device (`None`), `16000` Hz, `1` channel (mono), `16`-bit PCM (`2` bytes), `5.0` s default duration, `30.0` s max duration (`<= 300.0` s hard cap), relative output directory `data/recordings`.

### Microphone Detection (`karen.voice.microphone`)
- Uses `sounddevice` (`PortAudio`) with injectable backend support for hardware-free unit testing.
- `list_input_devices()`, `get_default_input_device()`, `select_input_device()` (by ID, exact name, or substring), and `validate_input_device()` (`check_input_settings` with `int16`).
- Gracefully handles missing microphones (`NoMicrophoneFoundError`) and invalid selections (`DeviceNotFoundError`).

### Explicit Bounded WAV Recording (`karen.voice.recorder`)
- `AudioRecorder` enforces `explicit_user_consent=True` (never activates microphone silently), bounded duration (`0 < duration <= max_duration_seconds`) with an automatic `threading.Timer` cutoff, `RawInputStream` capture, and stdlib `wave` output.
- `validate_wav_file()` verifies RIFF/WAV headers, sample rate, channels, 16-bit PCM width, and non-empty frames.
- `cleanup_recording()` deletes temporary WAV files when permanent retention is not requested.

## Day 5 — AI layer
`AssistantSession.process_message` → (validation, permissions) → history + system prompt → `AIProvider.generate` (`OllamaProvider`, HTTP to localhost) → save user + assistant messages → `ResponseContext`. Errors map to `AIConnectionError`, `AITimeoutError`, `AIModelNotFoundError`, `AIResponseError`, `AIInputError`; the session wraps them in `SessionError` without persisting the turn.

## Day 6 — AI Orchestration & Conversation Intelligence

### Layering
```text
karen.chat (CLI)
   │
   ▼
AssistantSession.process_message      ← governance: PermissionPolicy + AuditLogger
   │   (memory.save_message, memory.read, ai.generate evaluated & audited)
   ▼
AIOrchestrator.run_turn               ← karen.ai.orchestrator
   ├── PromptManager                  ← karen.ai.prompts   (system prompt, input validation)
   ├── ContextBuilder                 ← karen.ai.context   (bounded, ordered, de-duplicated history)
   ├── AIProvider.generate            ← karen.ai.ollama    (OllamaProvider, localhost HTTP)
   └── ConversationMemory.save_exchange ← karen.memory     (user + assistant in ONE transaction)
   │
   ▼
AIResult (karen.ai.models) → ResponseContext.ai_result
```

### Responsibilities
| Component | Responsibility |
| --- | --- |
| `PromptManager` | The only place system prompts live: identity, personality styles, response and safety instructions (`PromptTemplates`, `$assistant_name` substitution). Cleans/validates user input (control characters, empty, `KAREN_MAX_USER_MESSAGE_CHARS`). User text is never interpolated into the system prompt. `build_system_prompt()` kept for Day 5 compatibility. |
| `ContextBuilder` | Uses only `user`/`assistant` rows, sorts by id, collapses consecutive duplicates, keeps at most `KAREN_MAX_HISTORY_MESSAGES`, keeps the newest messages within `KAREN_MAX_CONTEXT_CHARS` (minus system prompt + current message), never starts the window with an assistant turn. |
| `AIOrchestrator` | Runs one turn; never raises for expected failures. Maps errors to `AIErrorKind` (`invalid_input`, `ai_unavailable`, `model_unavailable`, `timeout`, `empty_response`, `provider_error`, `persistence_failed`, `context_unavailable`). Cleans replies (control chars, leading `KAREN:` labels, `KAREN_MAX_RESPONSE_CHARS`). Logs counts/kinds only. |
| `AIResult` | `success`, `text`, `conversation_id`, `provider`, `model`, `error_kind`, `error_message` (fixed safe text), message ids, context/truncation info, duration. |
| `AssistantSession` | Still the only entry point. Evaluates `memory.save_message`, `memory.read` and the new `ai.generate` permission, delegates to the orchestrator, removes a conversation created for a failed turn, audits `process_turn` or `system.ai_generate` (denied) without message content, raises `SessionError(result=AIResult)` on failure. |
| `save_exchange()` | New memory helper: both messages are inserted in one SQLite transaction — a failed turn stores nothing and a retry cannot create duplicates. |

### Configuration (`ConversationConfig`, `KarenConfig.conversation`)
`KAREN_MAX_HISTORY_MESSAGES` (20, ≤500), `KAREN_MAX_CONTEXT_CHARS` (12000), `KAREN_MAX_USER_MESSAGE_CHARS` (4000), `KAREN_MAX_RESPONSE_CHARS` (8000), `KAREN_USER_PROFILE`, `KAREN_SYSTEM_PROMPT_EXTRA`. Model timeout remains `KAREN_LOCAL_AI_TIMEOUT_SECONDS`.

### Security
- Model replies are untrusted text: cleaned, bounded and stored only — never parsed into or executed as commands. `automation.*` remains `pending_confirmation`.
- Prompts contain no API keys, URLs or file paths; audit records and logs contain no message content; user-facing error messages contain no exception details.

## Day 7 — End-to-End Text Assistant Loop

### Streaming
- `AIProvider.generate_stream(messages, on_token)` — default implementation calls `generate()` and emits one chunk, so every provider supports it.
- `OllamaProvider.generate_stream` uses `/api/chat` with `stream: true` (NDJSON). Errors while connecting **or mid-stream** (timeout, `error` field, invalid JSON, stream ending without `done`) map to the existing `AIError` hierarchy. The HTTP helper was refactored into `_call(path, payload, timeout, reader)` shared by streaming and non-streaming requests.
- `AIOrchestrator.run_turn(..., on_token=)` strips control characters (incl. ANSI escape sequences) from every chunk before the callback, isolates callback failures, and persists **only after** the complete reply is validated. A failure mid-stream stores nothing.
- `AssistantSession.process_message(..., on_token=)` passes the callback through; governance is unchanged.

### Conversation management (`AssistantSession`)
| Method | Governance |
| --- | --- |
| `list_conversations(limit)` → `ConversationSummary` (id, title, timestamps, message_count) | `memory.read` |
| `open_conversation(id)` → recent history; sets active conversation | `memory.read` |
| `rename_conversation(id, title)` (cleaned, 1–200 chars) | `memory.rename_conversation` (new, allowed) |
| `delete_conversation(id, confirmed=)` | without `confirmed=True`: audited as `pending_confirmation` and refused; with it: `memory.delete_conversation` |

Memory additions: `rename_conversation()`, `count_messages()`. Audit records contain conversation ids only — never titles or message text.

### Automatic titles
`make_conversation_title()` derives a single-line title (≤ 60 chars) from the first user message when no title is given.

### Health check (`karen.doctor`)
`python -m karen --doctor` reports OK/WARN/FAIL for Python version, venv, `.env`, configuration, cloud keys (names only, never values), database integrity + schema version + counts (opened **read-only** via `mode=ro`; never created or migrated), log directory, Ollama service and model. Exit code 1 if any check fails.

### Terminal chat (`karen.chat.ChatApp`)
Command handling lives in `ChatApp` with injectable input/output so the full loop is unit-tested. Deletion requires typing `yes`.

### Prompt refinement
The user profile is now labelled as background to use only when relevant (the 3B model previously mentioned it unprompted).

## Day 8 — Offline Voice (Text-to-Speech & Speech-to-Text)

### Flow
```text
/voice  ──Enter = explicit consent──►  AudioRecorder.record(explicit_user_consent=True)   [voice.record_audio]
                                         │  16 kHz mono WAV (Day 4)
                                         ▼
                                   WindowsSTT.transcribe(wav)                             [voice.transcribe]
                                         │  recording deleted (unless KAREN_KEEP_RECORDINGS)
                                         ▼
                        "Heard: …" → user confirms → AssistantSession.process_message (Days 6–7, unchanged)
                                         ▼
                                   WindowsTTS.speak(reply)                                [voice.speak]
```

### Components
| Module | Responsibility |
| --- | --- |
| `voice/_powershell.py` | `run_powershell(script, payload, timeout)`: runs **constant** scripts via `powershell -NoProfile -NonInteractive -EncodedCommand`; data (text, paths, voice) is base64 UTF-8 JSON on **stdin**, results base64 JSON on stdout. Errors → `SpeechError`, `SpeechUnavailableError`, `SpeechTimeoutError`. |
| `voice/tts.py` | `TTSEngine` ABC; `WindowsTTS` (System.Speech): `list_voices`, `select_voice` (KAREN_TTS_VOICE, else `preferred_voice` gender, English first → Microsoft Zira), `speak`, `synthesize_to_wav` (16 kHz mono 16-bit). `prepare_speech_text` strips markdown, code blocks, URLs and control characters and caps length. |
| `voice/stt.py` | `STTEngine` ABC; `WindowsSTT` (System.Speech dictation, offline): validates the WAV, recognizes phrase by phrase, returns `Transcription(text, confidence, segments, engine)`; silence → `NoSpeechDetectedError`. Pluggable for a future Whisper engine. |
| `voice/pipeline.py` | `VoicePipeline.listen / speak / run_turn` with governance; `VoiceError(kind)` (`no_consent`, `permission_denied`, `recording_failed`, `no_speech`, `stt_unavailable`, `stt_failed`). TTS failures never lose a saved turn. |
| `chat.py` | `/voice [s]`, `/speak on|off`, `/voices`, `--speak`; voice pipeline created lazily so text chat works even without speech support. |
| `doctor.py` | CLI doctor adds Text-to-speech, Speech recognition and Microphone checks (never records or speaks). |

### Governance & privacy
- New allowed permissions: `voice.record_audio`, `voice.transcribe`, `voice.speak`. Recording without consent is refused and audited as `pending_confirmation`.
- Audit records for voice contain durations, character counts, segment counts and confidence only — never transcripts or replies.
- Everything runs locally; no audio or text leaves the machine.

### Configuration (`SpeechConfig`, `KarenConfig.speech`)
`KAREN_TTS_VOICE`, `KAREN_TTS_RATE` (−10..10), `KAREN_TTS_VOLUME` (0..100), `KAREN_TTS_MAX_CHARS`, `KAREN_STT_CULTURE`, `KAREN_SPEECH_TIMEOUT_SECONDS`, `KAREN_KEEP_RECORDINGS`, `KAREN_SPEAK_REPLIES`.

### Whisper STT (Day 8 follow-up)
- `voice/whisper_stt.py`: `WhisperSTT(STTEngine)` using `faster-whisper` 1.2.1 (CTranslate2, CPU, `int8`), model `base.en` in `models/whisper/base.en` (git-ignored). Loaded lazily once, `local_files_only=True`, VAD filter on, segments with `no_speech_prob ≥ 0.8` dropped, confidence = mean `exp(avg_logprob)`.
- `create_stt_engine(config)`: `KAREN_STT_ENGINE=auto` → Whisper when package + model are present, else `WindowsSTT`; `whisper` / `windows` force one. Used by chat, doctor and the manual voice test. The pipeline is unchanged (same `STTEngine` interface).
- Optional dependency declared in `pyproject.toml` as `[project.optional-dependencies] whisper`.

## Day 9 — Hands-Free Conversation

### End-of-speech detection (`voice/vad.py`)
`EndpointDetector` (pure Python, `array`): 30 ms frames → RMS. The first 0.3 s calibrate the noise floor
(20th percentile, **capped at RMS 500** so a user who starts talking immediately cannot inflate it); threshold =
noise × 3 clamped to [250, 2500]. Speech starts after 0.15 s of loud frames; the turn ends after
`KAREN_VAD_SILENCE_SECONDS` (0.9) of quiet, or reports `no_speech` after `KAREN_VAD_NO_SPEECH_TIMEOUT` (6 s).

### Recorder (`AudioRecorder.record_until_silence`)
`start_recording(..., endpoint=detector)` feeds each microphone chunk to the detector inside the audio callback;
when it ends, only the stop event is set (the PortAudio stream is never stopped from its own callback) and the
waiting thread calls `stop_recording()`. Still requires explicit consent and is capped by `max_duration_seconds`.
`record()` is unchanged.

### Streaming speech (`voice/speaker.py`)
- `SentenceSplitter` cuts streamed text at `. ! ? …` (+ closing quotes) followed by whitespace, or newlines.
- `StreamingSpeaker` speaks queued sentences in order on a worker thread, enforces `KAREN_TTS_MAX_CHARS` across the
  reply, sanitizes each sentence (`prepare_speech_text`), stops on the first error, and `stop()` interrupts instantly.
- `PowerShellSpeechServer`: one persistent constant-script synthesizer process per reply; init + each sentence are
  base64 JSON lines on stdin, acknowledgements on stdout (`ready` / `ok` / `err`), per-sentence timeout, kill on abort.
- `TTSEngine.open_stream()` (default: one `speak()` per sentence); `WindowsTTS.open_stream()` uses the server.

### Pipeline & chat
- `VoicePipeline.listen(until_silence=True)` uses the detector; a `no_speech` turn skips speech recognition and
  deletes the recording. `needs_confirmation()` applies `KAREN_VOICE_CONFIRM` (`auto` = ask below
  `KAREN_VOICE_AUTO_SEND_CONFIDENCE` 0.75). `open_speaker()` is governed by `voice.speak`.
- `ChatApp.send()` streams tokens to the screen **and** the speaker at the same time; Ctrl+C stops speech.
- `/talk`: one consent prompt, then listen → (stop phrase? leave) → (confidence < threshold? spoken re-ask, nothing
  sent) → `send(speak=True)` → listen again. Half-duplex: listening resumes only after KAREN finishes speaking, so she
  never hears herself. Two silent turns, "stop listening"/"goodbye", or Ctrl+C end the mode.

## Final Sprint — Integrated Desktop Assistant (v1.0.0)

### System overview
```text
                       +-------------------------------------------------------+
  User (keyboard/mic)  |  Desktop app (karen.ui, PySide6)  |  Terminal (karen.chat)  |
                       +---------------------------+---------------------------+
                                                   |
                                         KarenApp (karen.app)
           +-----------+-----------+---------------+-------------+-------------+-----------+
           |           |           |               |             |             |           |
   command router  AssistantSession  VoicePipeline  Productivity  URLGuardian  Documents  DesktopActions
   (commands.py)   (session.py)      (voice/)       Service       (security/)  Assistant  (automation/)
           |           |                 |               |             |             |           |
           |     AIOrchestrator          |               +------+------+             |           |
           |      Prompt/Context         |                      |                    |           |
           |           |                 |             PermissionPolicy + AuditLogger (governance)
           |   provider = Ollama | HybridRouter(Ollama, optional Anthropic)          |
           |                                                                         |
           +---------------------> SQLite (memory/: conversations, messages, preferences,
                                     audit_events, tasks, reminders - schema v3)
```

### Request flow for one chat message
1. The UI/CLI passes the user's text to `route_command()` first. Tasks, reminders, briefing, URL checks and desktop
   actions are handled locally (no AI call). Desktop actions are proposals from a **deterministic parser of the
   user's words**; `DesktopActions.run()` applies the sandbox, `PermissionPolicy` (automation → pending
   confirmation) and the confirmation dialog, then audits the decision.
2. Otherwise `AssistantSession.process_message()` runs the governed AI turn (Days 6–7): context selection, prompt,
   streaming generation, atomic persistence. Tokens stream to the UI and, if speaking is on, to the sentence speaker.

### New components
| Component | Notes |
| --- | --- |
| `app.KarenApp` | Builds provider (`create_provider`), session, productivity, desktop actions, URL guardian, documents, vision and (lazily) voice on one DB/policy/audit. `app_home()` = project folder, or `%LOCALAPPDATA%\KAREN` when frozen. |
| `commands.route_command` | Regex routing for reminders (`parse_when`), tasks, briefing, URL checks, desktop intents. |
| `productivity` | Schema V3 `tasks`/`reminders`; `ProductivityService` governs every write (`productivity.write`), audits ids only; reminders fire once (`pop_due_reminders`). |
| `security.url_analyzer` | Weighted indicators (scheme, userinfo, IP host, port, punycode/unicode, risky TLD, shortener, subdomains, hyphens, length, encoding, dangerous file, embedded URL, lure words, brand impersonation, typosquatting via Levenshtein on hyphen tokens). Score ≥50 high, ≥20 suspicious. Never fetches the URL. |
| `documents` | pypdf (≤300 pages), DOCX via zip/XML (DTD/entity declarations rejected), text; 25 MB limit; chunking + keyword retrieval; document wrapped in `<document>` and declared untrusted; always streams (slow CPUs). |
| `automation` | 7 actions with risk levels (read/open/modify); 8 allowlisted apps launched with fixed argv, `shell=False`; path sandbox (resolve + allowed roots); 35 blocked executable extensions; organize = move by type, unique names, JSON undo log. |
| `ai.cloud` | `AnthropicProvider` (Messages API via urllib, `claude-haiku-5-5` default) + `HybridRouter` (local/auto/cloud; auto falls back only on connection/model/timeout errors); `redact_secrets`; `create_provider` returns plain Ollama unless consent + key. |
| `ai.vision` | Local Ollama vision via `/api/show` capability check; image validation (type, magic bytes, 15 MB). |
| `voice.pipeline.wait_for_wake_word` | Opt-in; short VAD segments → local STT → `match_wake_word` (phrase must start the utterance); segments deleted; only detections audited. |
| `ui` | `MainWindow` with 7 pages, background `JobRunner`, plain-text bubbles (model text never rendered as HTML), confirmation dialogs, red mic indicator, tray notifications for reminders, settings writer that preserves other `.env` lines. |
| Ollama options | `num_ctx` 8192 (Ollama's default context silently truncated long prompts) and `keep_alive` 30m. |

### Voice commands & speech accuracy (post-sprint upgrade)
- Spoken turns in hands-free and wake-word modes go through `route_command()` exactly like typed text, so local
  commands and desktop actions work by voice. Permission is asked **by voice** via `VoicePipeline.confirm_by_voice()`
  (spoken question → stop-on-pause listen → `parse_yes_no`); refusal words anywhere, silence, errors or two unclear
  answers all mean **no**. `DesktopActions` still applies the sandbox and audits allowed/denied decisions.
- New allowlisted actions: `open_website` (http/https only; URL guardian verdict — High risk refused, Suspicious shown
  in the confirmation), `web_search` (query sent to Google, stated in the prompt), `take_note` (append-only file in
  `Documents\KAREN Notes`), `lock_screen` (`LockWorkStation`). Time/date answered locally by the router.
- `WhisperSTT`: default model `small.en` with automatic fallback to `base.en`; audio loudness-normalised (peak 0.7,
  max gain 8×); `hotwords="KAREN"` (a longer hint list was measured to drop spoken first words that appeared in it);
  VAD padding 300 ms; temperature fallback. `preload()` loads the model on the GUI main thread at startup — loading the
  native Whisper stack first on a worker thread closed the PyInstaller build (diagnosed with `logs/crash.log`).
- `tests/manual_stt_benchmark.py` reproduces the accuracy/speed comparison.
