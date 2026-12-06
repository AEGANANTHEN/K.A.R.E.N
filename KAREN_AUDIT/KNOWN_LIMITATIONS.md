# KAREN — Known Limitations, Technical Debt and Performance Bottlenecks

Consolidated from source inspection of all 52 modules in `src/karen/`, a full test run (2026-12-06), and the
project's own docs. Each item cites evidence (`src/karen/` paths unless stated). Items marked **(confirmed)** were
re-checked directly or executed in isolation during the audit. The other items come from code reading. Severity is the
auditor's judgement: **H** = breaks something or a real security gap, **M** = significant debt or UX problem,
**L** = minor.

---

## 1. Unfinished or inactive features

| Feature | State | Evidence |
| --- | --- | --- |
| Screenshot understanding (vision) | Code exists (`ai/vision.py`), **never run for real**: no vision model is installed. No governance or audit; raises plain `RuntimeError` | README feature table; `ai/vision.py` |
| Cloud AI (Anthropic) | Code exists (`ai/cloud.py`), **never called against the real API** (fake-only tests). Off by default | README; `TESTING_AND_QUALITY.md` |
| Cloud streaming | **Not implemented**. `AnthropicProvider` inherits the base non-streaming fallback, so the reply arrives as one chunk and speech starts late | `ai/provider.py:59-67` |
| Google Safe Browsing | Code exists, **unverified** (no key), and reachable **only** from the GUI Security page. Not used for chat URL checks or before `open_website` | `commands.py:100`, `app.py:59` |
| "Hey KAREN" wake word | Works as a **transcribe-everything loop**, not a wake-word detector (see §4). Tested only with fakes; never verified with a real microphone | `voice/pipeline.py:249-292` |
| Hands-free mode | Verified with a stand-in microphone only; not yet used live by the user | `docs/DAILY_PROGRESS.md` |
| Tool / function calling | **Does not exist.** The LLM cannot trigger any action; all actions come from a regex parser over the user's words | `commands.py:55`, `automation/intents.py:40` |
| Semantic / long-term memory | **Does not exist**: no embeddings, vector store, summarisation or cross-conversation recall | `ai/context.py`; no vector code anywhere |
| User preferences | Table is seeded on every start but **nothing reads it**. Settings really live in `.env` | `memory/preferences.py`, `session.py` |
| `KAREN_WAKE_WORD`, `KAREN_ACTIVATION_MODE` | Config values **never used**; the wake phrase is a hard-coded regex | `voice/pipeline.py:36` |
| `OPENAI_API_KEY`, `GEMINI_API_KEY` | In `.env.example` and checked by `--doctor`, **no consumer** | `doctor.py`, `.env.example` |
| Barge-in (interrupt by speaking) | Not implemented (half-duplex by design) | `voice/` |
| OCR for scanned PDFs | Not implemented | `documents/__init__.py` |
| Log/IOC/posture security analysis | Roadmap item, not implemented (security = URL heuristics only) | `docs/DEVELOPMENT_ROADMAP.md` |
| Installer, code signing, auto-update | Not implemented. `install_karen.ps1` only makes shortcuts to the **venv** Python | `tools/install_karen.ps1` |
| Reminders while KAREN is off | Reminders fire only from a 15 s QTimer in the running app | `ui/main_window.py` (`check_reminders`) |
| Desktop action history | In memory only, lost at exit | `automation/actions.py:170` |

## 2. Defects found during the audit

| Sev | Defect | Evidence |
| --- | --- | --- |
| H | **The venv's editable install points to an old project copy** in `Downloads\KAREN_day5\KAREN\src`, not this project. Subprocesses without `PYTHONPATH=src` cannot import `karen` (the one failing test). The Desktop shortcuts and the auto-start command (`pythonw -m karen.ui`) may run the **old Day-5 code or fail**: inferred, not run **(confirmed: `.venv/Lib/site-packages/__editable__.karen-0.1.0.dev0.pth`)** | `TESTING_AND_QUALITY.md` |
| H | **System prompt contradicts the product.** It tells the model "You cannot yet open apps, read files, run commands or browse the web" and that it runs "locally", even in cloud mode **(confirmed)** | `ai/prompts.py:39-50` |
| M | **Data location depends on the working directory.** In dev, `app_home()` returns `Path.cwd()`, so starting the UI from another folder without `--home` silently creates a new empty database and logs there **(confirmed)** | `app.py:34`, `session.py:192` |
| M | The installed `karen` console script ignores `--doctor` because `main(argv=None)` parses `[]` instead of `sys.argv` **(confirmed)** | `__main__.py:43` |
| M | **Duplicated output on fallback:** in `auto` mode a local timeout **mid-stream** falls back to the cloud. The user sees and hears the partial local reply followed by the full cloud reply. Untested | `ai/cloud.py:110,151-167` |
| M | Documents can be sent to the cloud provider while the UI labels the output "(local model)" | `app.py:60`, `ui/main_window.py:1159` |
| M | Intent mis-routing **(confirmed by executing `parse_intent`)**: "open readme.md" → opens `https://readme.md`; "open notepad.exe" → treated as a website; "find me a recipe…" / "look at this" → silent local file search, so the AI never sees the question | `automation/intents.py:23-31` |
| M | URL guardian false positives **(confirmed by executing `analyze_url`)**: `outlook.live.com` (35), `amazon.in` (20), `pineapple.com`, `github.com/paypal/x` rated Suspicious. Brand names are matched as substrings, and there is no public-suffix list | `security/url_analyzer.py:84-88,165-186` |
| M | Undo fragility: a corrupt undo log raises an error nothing catches and blocks undo permanently. An organize where every move failed writes an empty log that hides the previous one | `automation/actions.py:405-428` |
| L | "Remind me today 8am" said after 8 am is scheduled in the past, so it fires immediately. Only the no-day case is moved to tomorrow **(confirmed)** | `productivity/tasks.py:236-239` |
| L | The streaming sentence splitter breaks on newlines **before** code fences are stripped, so code blocks can be read aloud | `voice/speaker.py:25`, `voice/tts.py:26` |
| L | Cloud failures show an error message that blames Ollama | `ai/models.py:25` |
| L | `KAREN_LOCAL_PROVIDER` is not validated. A bad value aborts `KarenApp` construction | `config.py:334`, `app.py` |
| L | Installed package metadata says `0.1.0.dev0`, `pyproject.toml` says `1.0.0` | `pip list` |

## 3. Security weaknesses

Full detail is in `AUTOMATION_AND_SECURITY.md`.

| Sev | Weakness | Evidence |
| --- | --- | --- |
| H | **Voice modes trust any audio.** In wake-word or hands-free mode, anyone audible (TV, another person, a video) can issue a command *and* answer the spoken "yes" confirmation. There is no speaker verification and no confidence gate after the wake phrase | `ui/main_window.py:733-797`, `voice/pipeline.py:40-52`, `:743-744` |
| H | **Governance records decisions but does not enforce them.** `PermissionPolicy` is a static lookup table that writes an audit row. 9 of 23 rules are never consulted, including all three `deny` rules. Some callers ignore the decision (`security/url_analyzer.py:238`, `documents/__init__.py:187`). `purge_memory` proceeds on `pending_confirmation` after its own dialog. `.env` writes and the autostart registry write are audited after the fact, not permission-checked | `governance/permissions.py`, `permissions.py:100` (reason text still says "not yet active") |
| M | Apps are launched by bare name (`notepad.exe`, `shell=False`). Windows `CreateProcess` searches the current directory before System32, so a planted `notepad.exe` in the working directory (the project root, on the Desktop) could run instead. This follows from documented Windows search order; it was not exploited in the audit | `automation/actions.py:37-46,165`, `ui/__main__.py` |
| M | The 34-entry list of extensions that `open_file` refuses is incomplete: it misses `.py`, `.pyw`, `.msc`, `.chm`, `.settingcontent-ms`, `.appref-ms` and macro Office files | `automation/actions.py:51-55` |
| M | Sandbox gaps: in dev, the allowed Desktop root contains KAREN's own `.env`, `data/` (DB, audit, undo logs) and source. Organize does not check its destination folders (an `Images` junction escapes the sandbox). The note file has no symlink check | `automation/actions.py:310,380-411` |
| M | The document wrapper `<document>…</document>` is not escaped, so a document can close the tag and inject instructions. The protection rests only on a prompt instruction. The DOCX DOCTYPE/ENTITY check scans only the first 2000/5000 bytes | `documents/__init__.py:86,193` |
| M | Audit log: no tamper evidence (no hash chain), no retention. Action **results** are not recorded and the target is only `action:<name>`. Redaction misses JSON-style `"api_key": "x"`. Every checked URL's domain is stored | `governance/audit.py:28-31` |
| L | `KAREN_WAKE_ON_START` starts listening at launch with no dialog (consent was given when the setting was enabled), which differs from the README's "never activated silently" | `ui/main_window.py:1477-1485` |
| L | If the single-instance pipe fails to listen, the "Turn off KAREN" shortcut silently does nothing | `ui/__main__.py:189,218` |

## 4. Performance bottlenecks

| Sev | Bottleneck | Evidence |
| --- | --- | --- |
| H | **CPU-only inference on a 3B model.** A long document summary took about 62 s (`docs/DAILY_PROGRESS.md`). The cold first reply took about 14 s to the first spoken sentence (Day 9 measurement) | hardware: Iris Xe, 16 GB |
| H | **Wake word = continuous full Whisper transcription.** It records VAD segments (≤6 s), writes WAV, runs `small.en` on each and matches a regex. It keeps the CPU busy, the mic is closed while transcribing so speech is missed, and the energy-only VAD triggers on noise | `voice/pipeline.py:249-292`, `voice/vad.py` |
| M | Whisper `small.en` takes ~2.3 s per utterance (vs 0.75 s for `base.en`). Model preload **blocks the GUI main thread** at startup (needed to avoid a frozen-app crash) | `voice/whisper_stt.py:139-144`, `ui/main_window.py:261-286` |
| M | Many blocking calls run on the GUI thread: typed desktop actions including organize's file moves, document parsing (a 25 MB PDF freezes the UI), the Safe Browsing request, memory refresh (`limit=10000`), purge loop, the first TTS voice lookup (synchronous PowerShell), `speaker.stop()` (waits ≤5 s) and close (`jobs.wait(8000)`) | `ui/main_window.py:557,589,1125,1214,1276,1344-1377,1603`; `voice/speaker.py:242` |
| M | SQLite opens a **new connection per operation** and re-runs the pragmas. One AI turn uses about 12 connections. `refresh_conversations` adds about 51 more (N+1 message counts) on the GUI thread | `memory/database.py:127-163`, `session.py:525-536` |
| M | Every permission check is a database write (several per chat turn) | `governance/permissions.py`, `audit.py` |
| M | `Bubble.append` re-measures the whole text on every streamed token, so long replies get quadratically slower. Opening a conversation renders the full history as widgets (no virtualisation) | `ui/main_window.py:146-154` |
| L | A new PowerShell process starts per one-shot TTS/STT call and per streamed reply. Each utterance is written to WAV on disk and re-read. A new PortAudio stream is opened and the device re-checked on every recording | `voice/_powershell.py`, `voice/speaker.py`, `voice/recorder.py` |
| L | The context budget is counted in characters, not tokens (20 messages / 12,000 chars), so it can still overflow or waste the `num_ctx=8192` window | `ai/context.py` |
| L | Packaged app is ~940 MB (Qt + CTranslate2/ONNX/FFmpeg + Whisper weights) | `dist/` |

## 5. Architecture and code-quality debt

- **`ui/main_window.py` is a god class.** About 1,400 lines in one `MainWindow` mix views, controllers, threading and
  business rules, and call into `app.session`, `app.productivity`, `app.actions` and more directly. There are no
  view-models.
- **The voice loop is implemented twice**, in `chat.py:226-309` and `ui/main_window.py:725-870`, with diverging behaviour.
- **Thread safety.**
  - Voice workers write `MainWindow.conversation_id` and `self.speaker` from pool threads (`:800,810,820`).
  - `AssistantSession._active_conversation` is changed by whichever thread runs the turn.
  - `KarenApp.voice()` creates the voice pipeline lazily without a lock.
  - Read-only desktop actions write `actions.history` from a worker thread.
  - Only the voice loop can be cancelled. AI, document and vision jobs cannot.
- **Layering violations.**
  - `config.py:275` imports `karen.voice`.
  - `voice/pipeline.py` imports `karen.session`.
  - The UI imports `chat.is_stop_phrase`.
  - `app.py:51` sets the router's private `_audit` after construction.
- **Configuration is split.** `.env` is parsed in three places (`ai/cloud.py:203`, `app.py:47`, `doctor.py:177`).
  Cloud and vision settings live outside `KarenConfig`, and settings changes need a restart.
- **Migrations.** `_split_sql_statements` splits naively on `;`, there is no guard against a database newer than the
  code, and migrations are tested only on fresh databases.
- **Reminders.** "Find due reminders" and "mark them fired" are two separate steps, not one atomic operation.
- **Dead code.**
  - `VoicePipeline.run_turn` and `speak`, and `TTSEngine.synthesize_to_wav`, are used only by tests.
  - `chat.py:33` has an unused `OllamaProvider` import.
  - `main_window.py` has unused imports of `html` and `datetime`.
- **Stale docs and docstrings.**
  - `docs/ARCHITECTURE.md` still lists the wake word and cloud router as "pending".
  - It gives "7 actions / 35 extensions"; the code has 11 actions and 34 extensions.
  - It describes a control-flow diagram the code does not follow.
  - Docstrings in `config.py`, `__main__.py`, `ai/__init__.py`, `voice/__init__.py`, `stt.py`, `whisper_stt.py` and
    `preferences.py` still describe features as unimplemented.
  - The README says "305 tests"; the suite has 312.
- **Tooling.**
  - No git repository.
  - No CI.
  - No coverage tool.
  - No linter, formatter or type checker.
  - No lock file; only `>=` version ranges.
  - `pytest` is not declared as a dependency.
- **Tests tied to one machine.** `test_day1_environment` passes only on this exact machine and venv, so the suite
  cannot run on CI as written.

## 6. Test gaps (from `TESTING_AND_QUALITY.md`)

Test run on 2026-12-06: **310 passed, 1 failed (the editable-install issue in §2), 1 skipped (tray, no tray in Qt
offscreen mode)** in 150 s. No coverage data exists.

The following have no automated tests:
- the packaged `.exe` (the worst historical crash was frozen-app-only)
- `ui/__main__.py` launcher flags
- wake mode, the tray, and worker races or cancellation in the GUI (`main_window.py` has only 17 GUI tests)
- real-microphone wake word and false-trigger rate
- real Anthropic API, real vision
- Whisper `small.en` (automated tests use `base.en`)
- real desktop side effects (manual script only)
- migrations on populated databases
- the auto-mode mid-stream fallback
