# KAREN

**Hybrid Intelligent Personal AI Voice Assistant for Windows** — a local-first desktop assistant that you can
type or talk to. It remembers conversations, manages tasks and reminders, reads documents, checks suspicious
links, and performs a small set of approved desktop actions, always with your permission.

> **Status (v1.0.0, 2026-12-05):** Feature-complete for the final demonstration. 305 automated tests pass; the
> desktop app, local AI, voice input/output, tasks, reminders, documents, URL guardian and desktop actions were
> verified on the development laptop. Screenshot understanding and cloud AI are implemented but **not active**
> until you install a vision model / enable a cloud key (see *Feature status*).

![KAREN chat](docs/screenshots/01_chat.png)

## Feature status

| Feature | Status |
| --- | --- |
| Local AI chat (Ollama `llama3.2:3b`), personality, context, streaming | Implemented and verified |
| Persistent conversations (SQLite): continue, rename, delete, purge | Implemented and verified |
| Desktop app (PySide6): chat, sidebar, status, tasks, documents, security, desktop, memory/audit, settings | Implemented and verified |
| Voice input: push-to-talk, stop-on-pause, Whisper `small.en` offline STT (base.en fallback) | Implemented and verified (mic tested by user with base.en; small.en benchmarked) |
| Voice output: female voice (Microsoft Zira), sentence-by-sentence, stop button | Implemented and verified (heard by user) |
| Hands-free conversation (`/talk`, "Hands-free talk") | Implemented, verified with real components (stand-in mic); not yet tried by user |
| "Hey KAREN" wake word (opt-in) + spoken commands with spoken yes/no permission | Implemented, automated tests only — not manually verified |
| Tasks, reminders (notifications), daily briefing | Implemented and verified |
| Document intelligence: PDF/DOCX/TXT read, summarize, Q&A | Implemented and verified |
| URL security guardian (offline heuristics) | Implemented and verified |
| Optional Google Safe Browsing reputation check | Implemented, not verified (needs your API key) |
| Controlled desktop actions (allowlist, sandbox, confirmation, undo) | Implemented and verified |
| Hybrid cloud AI (Anthropic Claude) with explicit opt-in | Implemented, not verified (no API key configured) |
| Screenshot understanding (local vision model) | Implemented; **blocked** until a vision model is installed |
| Windows executable (PyInstaller) | Implemented and verified (launch + packaged speech self-test) |

## Requirements

- Windows 11, Python 3.11 (project `.venv`)
- [Ollama](https://ollama.com) running locally with a model: `ollama pull llama3.2:3b` (~2 GB)
- Optional: microphone and speakers for voice; a vision model for screenshots (`ollama pull moondream`, ~1.7 GB)

## Quick start (PowerShell)

```powershell
cd KAREN
.\.venv\Scripts\Activate.ps1
pip install -e ".[gui,whisper]"          # PySide6-Essentials, pypdf, faster-whisper (already installed here)
Copy-Item .env.example .env              # then edit .env if needed (never commit it)
python -m karen --doctor                 # read-only health check: Python, config, DB, Ollama, voice, microphone
python -m karen.ui                       # start the desktop app
```

Whisper models (one-time; both already downloaded on this laptop):

```powershell
python -c "from faster_whisper import download_model; download_model('small.en', output_dir='models/whisper/small.en')"   # ~464 MB, most accurate
python -c "from faster_whisper import download_model; download_model('base.en', output_dir='models/whisper/base.en')"     # ~141 MB, faster fallback
```

## Everyday use: KAREN on and off

One-time setup (already done on this laptop):

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_karen.ps1          # shortcuts + start at sign-in
powershell -ExecutionPolicy Bypass -File tools\install_karen.ps1 -Uninstall   # undo
```

| You want to… | Do this |
| --- | --- |
| Have KAREN ready after switching on the PC | Nothing — she starts in the **system tray** when you sign in (Settings → *Start KAREN automatically*) |
| Open her window | Click the tray icon, or double-click **KAREN** on the Desktop / Start Menu |
| Hide the window but keep her running | Click the window's **✕** |
| Stop the microphone but keep her running | Tray icon → **Stop listening** |
| **Turn her completely off** (e.g. before a proctored exam) | Desktop **Turn off KAREN**, or tray → **⏻ Turn KAREN off**, or the **⏻ Turn KAREN off** button in the app. No KAREN process remains and the microphone is released. |
| Turn her on again | Double-click **KAREN** (or sign out and back in) |
| Listen for "Hey KAREN" right after start-up | Settings → *Listen for "Hey KAREN" as soon as KAREN starts* (opt-in) |

Exam tip: auto-start brings KAREN back at the next sign-in. If you restart before an exam, use **Turn off KAREN**
again after signing in, or untick *Start KAREN automatically* in Settings.

## Using KAREN

**Desktop app** (`python -m karen.ui` or `dist\KAREN\KAREN.exe`): type in the chat or press the microphone
(the *Mic* indicator turns red while recording). Tick *Speak replies* to hear answers; *Hands-free talk* for a
continuous conversation; the *"Hey KAREN" wake word* box enables opt-in wake-word listening.

**Terminal**: `python -m karen.chat --speak` — commands: `/new /list /open ID /rename /delete ID /history
/voice /talk /wake /speak on|off /voices /help exit`.

Things KAREN does locally (in chat, typed or spoken):

| Say / type | What happens |
| --- | --- |
| `remind me to stretch in 20 minutes` / `... tomorrow 9am` / `... at 17:30` | Reminder with notification |
| `add task: finish the lab report`, `what are my tasks?`, `daily briefing` | Tasks & briefing |
| `is https://example.com/login safe?` | Offline phishing/malware heuristics (URL never visited) |
| `open notepad`, `open downloads`, `list my documents`, `find files named invoice` | Desktop actions (open = asks permission) |
| `open youtube`, `go to github.com`, `google best laptops`, `take a note: ...`, `lock my pc` | Website (URL guardian first; high-risk sites refused), web search, notes, lock — all ask permission |
| `what time is it?`, `what's the date?` | Answered instantly, offline |
| `organize my downloads`, `undo organize` | Sorts files into type folders after confirmation; never deletes; undoable |
| anything else | Answered by the local AI with conversation memory |

## Configuration

All settings live in `.env` (see `.env.example` for every option): model, personality, context limits, voice,
silence detection, confirmation policy, cloud opt-in, vision model, URL reputation, extra allowed folders.
The Settings page in the app can update the most common ones.

## Privacy & security

- Local by default: AI, speech recognition and speech synthesis run on this PC. Cloud AI is used **only** with
  `KAREN_CLOUD_ENABLED=true` **and** an API key; secrets are redacted before sending; each request is audited.
- The microphone is never activated silently: push-to-talk, hands-free and wake-word modes each require an
  explicit start and show a visible indicator. Recordings are deleted after transcription.
- Model output is never executed. Desktop actions come only from your own words via a fixed allowlist, are limited
  to your personal folders, and opening/moving anything requires confirmation. Organizing never deletes files.
- Every governed action is recorded in the audit log (Memory & Audit page) without message contents.

## Testing

```powershell
python -m pytest -q                                   # 305 automated tests (fakes for AI/cloud/hardware)
python tests\manual_ai_conversation_test.py           # real local model, multi-turn context
python tests\manual_day8_voice_test.py --live         # real microphone + speakers
python tests\manual_day9_handsfree_test.py            # real recorder/VAD/Whisper/LLM/speech chain
python tests\manual_gui_check.py                      # real desktop app + real AI, saves screenshots
```

## Building the Windows executable

```powershell
powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1 -IncludeWhisperModel
```

Creates `dist\KAREN\KAREN.exe`. Ollama and its model are **not** bundled (install separately). The exe keeps its
`.env`, database and logs in `%LOCALAPPDATA%\KAREN`.

## Project layout

```text
src/karen/
  app.py            KarenApp: wires every service to one session/database/governance
  commands.py       local command router (tasks, reminders, URL checks, desktop actions)
  session.py        AssistantSession: governed conversation turns, conversation management
  chat.py           terminal chat;  ui/  PySide6 desktop app;  doctor.py  health check
  ai/               Ollama provider, orchestrator, prompts, context, cloud provider + router, vision
  memory/           SQLite manager, migrations (v3), conversations, preferences
  governance/       PermissionPolicy, AuditLogger (secret redaction)
  voice/            recorder, VAD, Whisper/Windows STT, Zira TTS, streaming speaker, voice pipeline, wake word
  productivity/     tasks, reminders, natural time parsing, daily briefing
  security/         URL guardian;  documents/  PDF/DOCX/text intelligence;  automation/  desktop actions
docs/   ARCHITECTURE.md, DAILY_PROGRESS.md, DEVELOPMENT_ROADMAP.md, final reports, screenshots
tests/  automated tests (test_*.py) and manual verification scripts (manual_*.py)
tools/  build_exe.ps1, report generators, check_ollama.ps1
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md) · [Daily progress](docs/DAILY_PROGRESS.md) · [Roadmap](docs/DEVELOPMENT_ROADMAP.md)
- `docs/KAREN_Final_Project_Report.pdf` · `docs/KAREN_Final_Test_Report.pdf`

## "Hey KAREN" — hands-free control of your PC

1. Desktop app: tick **"Hey KAREN" wake word** (or type `/wake` in the terminal chat) and confirm.
2. Say **"Hey KAREN, open Notepad"** (or "Hey KAREN" … wait for *"Yes?"* … then your request).
3. For anything that opens, changes or sends something, KAREN **asks out loud**: *"Do you want me to open the
   application 'Notepad'? Please say yes or no."* Only a clear **yes** proceeds; silence, "no", "wait", "cancel" or
   anything unclear means **no**. Reminders, tasks, time/date and questions are answered directly.
4. Untick the box (or press Ctrl+C in the terminal) to stop listening. The *Mic* indicator shows when audio is captured.

Speech recognition: Whisper `small.en` (offline). Measured on this laptop (32 synthetic utterances, two voices,
fast/slow, noisy and very quiet): 3.1 % word error rate (remaining errors were "five" → "5" style formatting) at
~2.3 s per sentence, vs 4.2 % / 0.75 s for `base.en`. Set `KAREN_WHISPER_MODEL_DIR=models/whisper/base.en` for speed.
