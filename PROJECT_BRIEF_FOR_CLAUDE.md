# KAREN — Full Project Brief (for brainstorming new ideas)

## 1. What KAREN is

**KAREN** is a **local-first, privacy-focused personal AI voice assistant for Windows 11**, built in Python as a
B.Tech Cyber Security & Digital Forensics student project. You can **type or talk** to it. It:

- chats using a **local LLM** (no internet needed) and remembers past conversations,
- listens and speaks (offline speech-to-text + female text-to-speech, "Hey KAREN" wake word, hands-free mode),
- manages **tasks, reminders and a daily briefing**,
- **reads and answers questions about documents** (PDF / DOCX / TXT),
- **checks suspicious URLs** for phishing/malware signs without visiting them,
- performs a **small allowlisted set of desktop actions** (open apps/folders/websites, search files, organize
  Downloads, take notes, lock PC), always **asking permission first** and logging every decision to an audit trail.

Core philosophy: **local by default, nothing runs without the user's consent, model output is never executed, every
governed action is audited (without storing message content).**

**Status:** v1.0.0 (2026-12-05), feature-complete for the final demo. **305 automated tests pass.** It ships as a
desktop app (PySide6), a terminal chat, and a packaged Windows `.exe` (PyInstaller).

**Development hardware:** Intel Iris Xe integrated GPU, ~16 GB RAM, CPU-only inference. Everything is tuned
to run on a modest laptop.

---

## 2. Technology stack

| Area | Technology |
| --- | --- |
| Language / runtime | **Python 3.11** (project `.venv`), Windows 11 |
| Packaging | `pyproject.toml` (setuptools), **PyInstaller 6** → `dist\KAREN\KAREN.exe` (one-folder, windowed) |
| Desktop UI | **PySide6 (Qt 6)**: main window with 7 pages, system tray, notifications, dialogs, background job runner |
| Local LLM | **Ollama** (localhost HTTP API) running **`llama3.2:3b`**; streaming NDJSON, `num_ctx=8192`, `keep_alive=30m`. Talks to Ollama using only the Python standard library (urllib), no SDK. |
| Cloud LLM (optional, off by default) | **Anthropic Claude Messages API** (`claude-haiku-5-5` default) via urllib; `HybridRouter` with `local` / `auto` / `cloud` modes |
| Vision (optional, not yet active) | Local Ollama vision model (e.g. `moondream`) for screenshot understanding |
| Speech-to-text | **faster-whisper 1.2** (CTranslate2, CPU, int8) with Whisper **`small.en`** (3.1 % WER, ~2.3 s per utterance) and **`base.en`** fallback (4.2 % WER, ~0.75 s); fallback to the **Windows System.Speech** dictation recognizer |
| Text-to-speech | **Windows System.Speech**, female voice **Microsoft Zira**, driven through a persistent PowerShell "speech server" process (sentence-by-sentence streaming) |
| Audio capture | **sounddevice** (PortAudio), 16 kHz mono 16-bit WAV, stdlib `wave` |
| Voice activity detection | Custom pure-Python RMS **endpoint detector** (noise-floor calibration, stop-on-pause) plus Silero VAD inside Whisper |
| Database | **SQLite** (WAL, foreign keys), custom **schema migration engine** (currently v3) |
| Documents | **pypdf** (PDF, ≤300 pages), DOCX parsed directly via zip/XML (DTD/entities rejected for XXE safety), plain text |
| Security analysis | Own offline URL heuristic engine (Levenshtein typosquat detection etc.); optional **Google Safe Browsing** API |
| Windows integration | PowerShell (`-EncodedCommand`, data over stdin), `subprocess` with `shell=False`, HKCU Run key auto-start, `LockWorkStation`, Windows named pipe for single-instance control, WScript.Shell shortcuts |
| Testing | **pytest** (305 tests using fakes for AI/cloud/hardware) + manual real-hardware scripts |
| Tooling | PowerShell scripts (build exe, install shortcuts and auto-start, check Ollama), custom stdlib PDF report generator, diagram generator |

Main optional dependency groups: `whisper = faster-whisper`, `gui = PySide6-Essentials + pypdf`, `build = pyinstaller`.
Required runtime dependency: `sounddevice` only.

---

## 3. Architecture

```text
 User (keyboard / microphone)
        │
 ┌──────┴────────────────────────────┐
 │ Desktop app (karen.ui, PySide6)   │  Terminal chat (karen.chat)
 └──────┬────────────────────────────┘
        ▼
   KarenApp (karen.app) ── wires every service onto ONE database / policy / audit logger
        │
        ├─ route_command()  (commands.py) ── deterministic regex router, handled locally, no AI call:
        │        reminders · tasks · briefing · URL checks · desktop actions · time/date
        │
        ├─ AssistantSession (session.py) ── governed AI turn
        │        └─ AIOrchestrator → PromptManager + ContextBuilder → Provider (Ollama | HybridRouter → Claude)
        │                                   → ConversationMemory.save_exchange (atomic)
        ├─ VoicePipeline (voice/)  recorder → VAD → Whisper/Windows STT … TTS speaker, wake word, spoken yes/no
        ├─ ProductivityService (productivity/)  tasks, reminders, natural-time parsing, daily briefing
        ├─ URLGuardian (security/)
        ├─ DocumentAssistant (documents/)
        ├─ DesktopActions (automation/)  allowlist + path sandbox + confirmation + undo
        └─ Vision (ai/vision.py)
                 │
     PermissionPolicy + AuditLogger (governance/)  ← every side effect passes through here
                 │
     SQLite: conversations, messages, user_preferences, audit_events, tasks, reminders, schema_migrations
```

**Request flow:** text (typed or transcribed) → `route_command()` first → if it is a local command, run it (desktop
actions need confirmation) → otherwise a governed AI turn: validation, permission check, bounded context, streamed
generation (tokens go to the UI and the sentence speaker at the same time), atomic save, audit.

### Source layout (~10,300 lines of Python in `src/karen`, ~6,400 lines of tests)

```text
src/karen/
  app.py, commands.py, session.py, chat.py, config.py, doctor.py, autostart.py, gui.py
  ai/            ollama.py, cloud.py, orchestrator.py, prompts.py, context.py, models.py, provider.py, vision.py, errors.py
  memory/        database.py, migrations.py, conversations.py, preferences.py
  governance/    permissions.py, audit.py
  voice/         recorder.py, microphone.py, vad.py, stt.py, whisper_stt.py, tts.py, speaker.py, pipeline.py, _powershell.py
  productivity/  tasks.py (+ reminders, time parsing, briefing)
  security/      url_analyzer.py
  documents/     PDF/DOCX/TXT intelligence
  automation/    actions.py, intents.py
  ui/            main_window.py (~1,600 lines), theme.py, workers.py, instance.py
tests/  test_day1…day9, test_final_* (automated); manual_* (real hardware/model checks)
tools/  build_exe.ps1, install_karen.ps1, check_ollama.ps1, report generators, make_diagrams.py
docs/   ARCHITECTURE.md, DAILY_PROGRESS.md, DEVELOPMENT_ROADMAP.md, daily audit PDFs, final reports, screenshots
```

---

## 4. Features in detail

### 4.1 AI chat and memory
- Local LLM (Ollama `llama3.2:3b`) with **streaming** replies and configurable **personality**.
- `PromptManager` centralizes the system prompt (identity, personality, safety rules, optional user profile).
  User text is never interpolated into the system prompt.
- `ContextBuilder`: bounded history (20 messages / 12,000 characters by default), de-duplicated, oldest dropped first.
- Persistent conversations in SQLite: continue, list, open, rename, delete (with confirmation), automatic titles.
- A user and assistant message pair is saved in **one transaction**, so a failed turn stores nothing.
- Error taxonomy (`ai_unavailable`, `timeout`, `model_unavailable`, `empty_response`, …) with safe user-facing messages.
- **Hybrid cloud router (opt-in):** `local` = never cloud; `auto` = local first, Claude only if local is down;
  `cloud` = Claude only. Requires `KAREN_CLOUD_ENABLED=true` and an API key. **Secrets are redacted** before sending,
  and every cloud request is audited.

### 4.2 Voice
- **Push-to-talk** with **stop-on-pause** (custom VAD: 0.9 s silence ends a turn; 6 s with no speech times out).
- **Whisper `small.en`** offline STT, loudness normalization, hotword "KAREN". Tuning found that a long hotword list made
  Whisper drop spoken first words, so it was reduced to the name only.
- **Female voice (Zira)**, spoken **sentence by sentence while the reply is still streaming**, with a stop button.
- **Hands-free mode** (`/talk`): listen → reply → listen again. It is half-duplex, so KAREN never hears herself.
  Stop phrases such as "goodbye" and "stop listening" end it.
- **"Hey KAREN" wake word** (opt-in): short VAD segments → local STT → phrase match. Segments are deleted and only
  detections are audited.
- **Spoken permission:** "Do you want me to open Notepad? Please say yes or no." Only a clear *yes* proceeds.
  Silence or an unclear answer counts as *no*.
- Confidence-based auto-send (`auto` mode asks for confirmation below 0.75 confidence).
- Recordings are deleted after transcription, and the microphone is never activated silently.

### 4.3 Productivity
- Tasks (`add task: …`, `what are my tasks?`), reminders with natural time parsing (`in 20 minutes`, `tomorrow 9am`,
  `at 17:30`), tray notifications, and a **daily briefing**.

### 4.4 Document intelligence
- Read PDF, DOCX and TXT (25 MB limit), **summarize**, and answer questions through chunking plus keyword retrieval.
- Document content is wrapped as **untrusted** in the prompt (prompt-injection mitigation). Output is always streamed
  because CPU inference is slow (a long summary took about 62 s).

### 4.5 URL Security Guardian (cybersecurity feature)
- Offline weighted heuristics: scheme, userinfo (`@` trick), IP-address host, unusual port, punycode/Unicode homographs,
  risky TLDs, URL shorteners, excessive subdomains or hyphens, length, encoding, dangerous file extensions, embedded
  URLs, lure words ("login", "verify"…), **brand impersonation**, and **typosquatting** (Levenshtein distance, e.g.
  `micros0ft-login`).
- Score ≥ 50 = High risk, ≥ 20 = Suspicious. **The URL is never fetched.** Optional Google Safe Browsing reputation check.
- Also gates "open website" commands: high-risk sites are refused, and suspicious ones show a warning in the confirmation.

### 4.6 Controlled desktop automation
- Actions: open an allowlisted app (Notepad, Calculator, Paint, File Explorer, Task Manager, Snipping Tool, Settings,
  Control Panel), open folders/files, list/search files, **organize Downloads by file type** (never deletes, unique
  names, JSON undo log, `undo organize`), open website, web search, take note (append-only file in
  `Documents\KAREN Notes`), lock PC, and answer time/date.
- Safety: a **deterministic parser of the user's own words** (LLM output is never executed), fixed argv with
  `shell=False`, a **path sandbox** limited to user folders plus configured extras, **35 blocked executable extensions**,
  risk levels (read/open/modify), confirmation dialogs, and an audit entry for every allow/deny decision.

### 4.7 Governance and audit
- `PermissionPolicy` returns `allowed` / `denied` / `pending_confirmation` per action (e.g. `ai.generate`,
  `voice.record_audio`, `memory.delete_conversation`, `automation.*`). Unknown actions fail safe to
  "needs confirmation".
- `AuditLogger` stores category, action, decision, actor, target and reason in SQLite. It **redacts secrets** (API
  keys, passwords, bearer tokens) and **never stores message content or transcripts**.
- A Memory & Audit page in the UI shows the trail.

### 4.8 Desktop app and everyday use
- PySide6 window with 7 pages: **Chat, Tasks, Documents, Security (URL checks), Desktop actions, Memory & Audit,
  Settings**. It also has a red mic indicator, "Speak replies", "Hands-free talk" and "Hey KAREN" toggles, and a
  settings writer that edits `.env` without breaking other lines.
- System tray: Show / Stop listening / **Turn KAREN off**. Closing the window hides it to the tray.
- **Auto-start at sign-in** (HKCU Run key, no admin rights, starts minimized), **single instance** via a user-only
  named pipe, `--quit` to fully shut down (e.g. before a proctored exam), Desktop and Start Menu shortcuts.
- `python -m karen --doctor`: a read-only health check of Python, venv, config, DB integrity, Ollama, TTS, STT and microphone.
- The packaged exe stores user data in `%LOCALAPPDATA%\KAREN`. Ollama is installed separately.

---

## 5. Configuration (`.env`)
Over 40 `KAREN_*` settings: assistant name, personality, voice, wake word, AI mode, Ollama URL/model/context/keep-alive,
cloud enable/model, DB path, logging, audio device/rate/durations, history and context limits, user profile, TTS
voice/rate/volume, STT engine and Whisper model/compute type/beam size, VAD thresholds, voice-confirm policy, vision
model, Safe Browsing key, and extra allowed folders.

---

## 6. Development process
- Planned as a 35-day roadmap; Days 1–9 were built incrementally and the rest was compressed into a final sprint.
- Each day produced tests and an audit report PDF. The test count grew from 85 to 129, 164, 199, 211, 246, 293 and finally 305.
- Real bugs found and fixed: the VAD noise floor was inflated when the user spoke immediately; Ollama's default context
  silently truncated long documents; the URL analyzer gave false positives on free text and missed a typosquat; the
  frozen exe crashed when Whisper was first imported on a worker thread; and the single-instance pipe had a race.

---

## 7. Known limitations and deferred work
- **Vision/screenshot understanding** is implemented but inactive (no vision model installed).
- **Cloud AI** is implemented but unverified (no API key configured).
- The wake word and hands-free mode are verified by automated tests and stand-in microphone tests, but have only
  partially been tried live by the user.
- Deferred items: **semantic/long-term memory (embeddings/RAG)**, **barge-in** (interrupting KAREN by speaking),
  **OCR for scanned PDFs**, **log/IOC/system security-posture analysis**, installer and auto-update, cloud streaming,
  and multi-language support.
- The 3B local model is small, so reasoning quality is limited. CPU-only inference is slow for long documents.
- Document Q&A uses keyword retrieval, not embeddings.
- Windows-only: it depends on System.Speech, PowerShell and the registry.

---

## 8. What I'd like from you

Please suggest ideas to improve and extend KAREN, keeping its **local-first, privacy-first, permission-gated**
design and the constraint of a **CPU-only laptop (Intel Iris Xe, 16 GB RAM)**. In particular:

1. **New features** that fit a cybersecurity and digital forensics student's assistant (for example, security
   posture checks, log/IOC analysis, phishing email analysis, file hash/malware lookups, forensics helpers).
2. **Better intelligence:** semantic memory/RAG on a CPU budget, better local models, tool calling, agents.
3. **Voice UX:** barge-in, faster response latency, better wake word (a dedicated wake-word engine), multilingual support.
4. **Security hardening** of the assistant itself (prompt injection, permission model, audit integrity).
5. **Architecture, code quality, testing and packaging** improvements (installer, auto-update, plugin system).
6. Ideas that would make this stand out in a **final-year project demo/viva**, and a suggested priority order.
