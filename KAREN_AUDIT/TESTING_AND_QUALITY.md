# KAREN 1.0 — Testing and Quality Audit

Audience: an external engineer planning the "KAREN 2.0" redesign.
Scope: everything under `tests/`, the test configuration in `pyproject.toml`, quality tooling, and the test history in `docs/DAILY_PROGRESS.md`.
Method: every test file was read or searched; test counts come from an AST walk (functions whose names start with `test`); the suite was run on the project's own laptop (Windows 11, project `.venv`, Python 3.11) on 2026-12-06. Unless marked "historical" or "from docs", every number below was measured during this audit.

---

## 1. Summary

| Item | Status |
|---|---|
| Automated tests collected by pytest | **312** test methods in 16 `test_*.py` files |
| Manual verification scripts | 9 `manual_*.py` files (not collected by pytest) |
| Result of the run for this audit | **310 passed, 1 failed, 1 skipped** (plus 30 subtests passed) in 150.56 s, with nothing deselected. The one failure is an environment problem (a stale editable install), not a logic bug. It passes when `PYTHONPATH=src` is set (see section 4) |
| Coverage measurement | **None.** `coverage` / `pytest-cov` are not installed; no coverage data has ever been recorded |
| Linter / type checker | **None installed or configured** (no ruff, flake8, mypy, pylint, black; no config sections) |
| CI | **None** (no `.github/`, no CI files of any kind) |
| Version control | **No git repository** (`.gitignore` exists, but there is no `.git`) |
| `compileall -q src` | exit 0, no errors |
| TODO / FIXME / XXX in source | none found |

In short: there is a sizable, well-isolated unit and integration suite that runs fast, uses fakes for almost everything, and passes. What is missing is everything around it: coverage numbers, static analysis, CI, version history, and automated checks of the parts that touch real hardware, the real cloud API, most of the GUI, and the packaged `.exe`.

---

## 2. Test structure and conventions

- **Layout:** a flat `tests/` folder, no `conftest.py`, no `pytest.ini`. Configuration is in `pyproject.toml`:
  ```toml
  [tool.pytest.ini_options]
  pythonpath = ["src"]
  testpaths = ["tests"]
  ```
  `test_day1_environment.py` also adds `src/` to `sys.path` itself.
- **Framework:** every test is a `unittest.TestCase` subclass (run by pytest). There are no pytest fixtures, parametrize markers or plugins. Variants are done with `subTest` or loops.
- **Naming:** files are named after the build schedule (`test_day1_…` to `test_day9_…`, then `test_final_…`) rather than after the modules they test. In practice each file is a feature or milestone suite that cuts across several modules (for example `test_final_features.py` covers 8 subsystems). For 2.0 it would be worth reorganising by module.
- **Isolation:** tests use `tempfile.TemporaryDirectory()` SQLite databases and folders. Configuration is built with `load_config(env_file="definitely-missing.env", environ={...})`, so the real `.env` and `data/karen.db` are never read. Desktop actions are sandboxed to a temporary "home" with injected `launcher`, `opener`, `browser` and `locker` callables.
- **Dependency injection:** production classes accept their side-effecting collaborators as constructor arguments (`runner=` for PowerShell, `model_factory=` for Whisper, `opener=` for HTTP, `launcher=` for processes, a `winreg` stand-in for the registry, a `sounddevice`-like backend). That is what makes the suite possible, and 2.0 should keep the pattern.
- **Gating:** real-component tests use `@unittest.skipUnless(<runtime probe>)`. The probe actually checks whether the engine works (for example `WindowsSTT(...).is_available()`, whether the Whisper model folder exists, or `import PySide6`). There are **no environment-variable switches** and no pytest markers to turn the real-component tests off. On this laptop they always run.
- **GUI:** Qt tests set `QT_QPA_PLATFORM=offscreen` through `os.environ.setdefault`, then drive the real `MainWindow`.
- **Privacy assertions:** several tests check that secrets and message text never reach the audit log or logs (for example `TOPSECRETPHRASE` and `SECRETSPOKENWORDS` are sent, then searched for in the audit log).

---

## 3. Per-file inventory

### 3.1 Automated tests (collected by pytest)

| File | Lines | Tests | Covers | Fakes / mocks | Real components |
|---|---:|---:|---|---|---|
| `test_day1_environment.py` | 85 | 6 | Python 3.11 runtime, running inside the project `.venv`, all packages importable, config defaults and `.env` versus environment precedence | none | **Depends on the environment:** fails outside the project `.venv` and on Python ≠ 3.11 (this happened in the Day 5 sandbox) |
| `test_day2_governance.py` | 161 | 4 | `PermissionPolicy`, `AuditLogger`, `sanitize_audit_text` redaction | temporary SQLite | — |
| `test_day2_memory.py` | 197 | 7 | `DatabaseManager`, conversation and message CRUD, cascade delete | temporary SQLite | — |
| `test_day3_migrations_prefs.py` | 301 | 22 | schema migrations V1 and V2, migration history, `PreferenceStore` CRUD and validation | temporary SQLite | — |
| `test_day3_session.py` | 194 | 17 | `AssistantSession` lifecycle, `process_message`, permissions, audit | temporary SQLite | — |
| `test_day4_audio.py` | 320 | 10 | `AudioConfig`, microphone discovery and selection, `AudioRecorder` consent, timeouts, WAV validation, permission and empty-stream errors | `_FakeAudioBackend` / `_FakeRawInputStream` (an in-memory stand-in for `sounddevice`) | — |
| `test_day5_ai.py` | 244 | 19 | `OllamaProvider` (availability, model check, chat, timeouts, error mapping), session and AI integration | **in-process fake Ollama `HTTPServer`** on 127.0.0.1:0; `FakeProvider` | — |
| `test_day6_orchestration.py` | 463 | 44 | `PromptManager`, `ContextBuilder`, `AIOrchestrator`, structured results and errors, Day 6 session integration | fake providers; one test connects to `127.0.0.1:1` to get a real "connection refused" | — |
| `test_day7_assistant_loop.py` | 540 | 35 | Ollama NDJSON streaming, streaming turns, automatic titles, conversation list/rename/delete, `doctor`, `ChatApp` terminal loop | **fake streaming Ollama `HTTPServer`**; scripted stdin/stdout | — |
| `test_day8_voice.py` | 544 | 35 | speech text preparation, PowerShell runner (injection-safe data over stdin), `WindowsTTS`, `WindowsSTT`, `VoicePipeline`, chat `/voice` commands, doctor speech checks | `FakeRunner` (PowerShell), `mock.patch` on `subprocess.run`, `FakeRecorder`, `FakeSTT`, `FakeTTS` | **`TestWindowsSpeechIntegration` (2 tests):** real Zira TTS writes a WAV file, then real Windows STT transcribes it; gated by `skipUnless(_windows_speech_available())`. No microphone, and nothing is played aloud (TTS goes to a file) |
| `test_day8_whisper.py` | 187 | 12 | `WhisperSTT` (segments, confidence, no-speech, errors, lazy load), `create_stt_engine` selection, config validation | `FakeModel` via `model_factory=` | **`TestWhisperIntegration` (2 tests):** the real `faster-whisper` `base.en` model in `models/whisper/` plus real Windows TTS to a WAV file; gated by `skipUnless(_integration_ready())`. One more test is gated on `faster-whisper` being installed |
| `test_day9_handsfree.py` | 598 | 35 | `EndpointDetector` (VAD), `record_until_silence`, `SentenceSplitter`, `StreamingSpeaker`, `PowerShellSpeechServer` protocol, pipeline auto-send policy, `/talk` hands-free mode, stop phrases | `ScriptedMicBackend` (reuses Day 4's fake backend), `_FakeProc` (persistent PowerShell process), fake STT/TTS | **`TestWindowsDay9Integration` (2 tests):** a real persistent SAPI speech process speaking at **volume 0**, so it is silent but does use the audio output device; real TTS WAV through the real endpoint detector. Gated by `skipUnless(_windows_tts_ready())` |
| `test_final_features.py` | 628 | 34 | productivity (schema V3, tasks, reminders, time parsing, briefing), URL guardian, documents (txt/docx/pdf, chunking, prompt-injection-as-data), desktop actions (sandbox, confirmation, organise and undo, intent parser), hybrid AI router and redaction, `AnthropicProvider` request shape and HTTP errors, vision interface, wake-word matcher and wait loop, command router, `KarenApp` | `opener=` fake HTTP for Anthropic and vision; injected `launcher`/`opener`; fake recorder and STT for the wake word; `Echo` provider | — (no network, no real cloud call) |
| `test_final_gui.py` | 278 | 13 | real `MainWindow` (offscreen) with the real backend: send and persist, AI failure, conversation new/open/delete, speak replies, chat commands, Desktop/Tasks/Security/Documents/Memory pages, push-to-talk confident and low-confidence paths, Settings writing `.env` (in a temporary working directory) | `FakePipeline` and `FakeSpeaker`, fake AI, injected desktop launcher | real Qt (offscreen); gated on `PySide6` being importable |
| `test_final_startup.py` | 196 | 7 | `AutoStart` registry Run key, launch and quit command strings, single-instance local-pipe server (`show`, `quit`, rejects unknown commands), tray "close hides / Turn off quits", autostart and wake-on-start settings, stop listening | `FakeWinreg` | **real child process** (`subprocess.Popen(sys.executable -c ...)`) sending `show` and `quit` over a **uniquely named** pipe `KAREN-test-<pid>`; real system tray (skipped if none). Gated on PySide6 |
| `test_final_voice_actions.py` | 276 | 12 | new safe actions (website through the URL guardian, web search, note, lock), spoken yes/no confirmation, voice-routed commands in hands-free mode, Whisper accuracy settings | injected `browser`, `locker`, `launcher`; fake speaker and STT | — |
| **Total** | **5,214** | **312** | | | 6 real-engine tests plus the Qt-based tests |

### 3.2 Manual scripts (`tests/manual_*.py`, not collected; **not run for this audit**)

| Script | Lines | What it needs / does |
|---|---:|---|
| `manual_memory_test.py` | 105 | Interactive. Exercises conversation persistence on a temporary SQLite database. |
| `manual_microphone_test.py` | 61 | **Real microphone.** Lists devices, asks for consent, records 2 seconds to a temporary WAV file, validates it and deletes it. |
| `manual_ai_conversation_test.py` | 140 | **Real Ollama** with `KAREN_OLLAMA_MODEL` installed. Two-turn context check. `--use-project-db` would use the real database. |
| `manual_day7_live_test.py` | 114 | **Real Ollama.** Streaming, context, list/rename/delete, integrity check on a temporary database. |
| `manual_day8_voice_test.py` | 137 | Default: Zira to WAV, then real STT, real Ollama and real TTS to WAV (silent). `--live`: **your microphone and speakers.** |
| `manual_day9_handsfree_test.py` | 156 | Stand-in microphone fed through the real recorder and VAD, then Whisper or Windows STT, streaming llama3.2:3b, and a persistent speaker at volume 0. Measures time to first speech. |
| `manual_gui_check.py` | 109 | Real window with **real Ollama** on a temporary database. Saves screenshots and closes itself. |
| `manual_stt_benchmark.py` | 107 | Word error rate and latency of the installed Whisper models on synthetic Zira/David speech with noise. |
| `manual_all_actions_check.py` | 254 | **Real side effects on the PC:** opens apps, Explorer, YouTube and a Google search tab, appends to `Documents\KAREN Notes`, organises and undoes a temporary folder, KAREN speaks aloud. "Lock my PC" is deliberately not executed. |

The results of these scripts exist only as prose in `docs/DAILY_PROGRESS.md` and in the PDF reports. They are not machine-checked or repeatable without a person present.

---

## 4. Actual run results (this audit)

### Pre-run safety review
- `Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'karen' }` showed **no running KAREN app**. The only matches were VS Code, another IDE agent and shells whose command lines contain the folder name.
- `test_final_startup.py` sends `show` and `quit` only over a **uniquely named pipe** (`KAREN-test-<pid>`), never the real instance's pipe. `quit_command()` is only string-checked, never executed. Turn-off is tested on an in-process window.
- Microphone: no automated test opens a real input stream (all use fake backends).
- Sound: the real-engine tests write TTS to WAV files. `test_real_persistent_speaker_silent` speaks through the real audio device at **volume 0**. That is silent by design and was **allowed to run**.
- Desktop actions: all tests inject `launcher`, `opener`, `browser` and `locker` fakes and sandbox to temporary folders.
- Conclusion: **no tests were deselected.**

### Command
```
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -rs --durations=15
```
This was run from the project root on 2026-12-06. (`-rs` and `--durations` only add reporting.)

### Result
```
1 failed, 310 passed, 1 skipped, 30 subtests passed in 150.56s (0:02:30)
SKIPPED [1] tests\test_final_startup.py:148: no system tray in this environment
FAILED tests/test_final_startup.py::TestInstanceChannel::test_show_and_quit_commands
    AssertionError: False is not true   (test_final_startup.py:107)
  captured stderr of the child process:
    ModuleNotFoundError: No module named 'karen'
```

**Slowest tests:**

| Time | Test |
|---|---|
| 20.09 s | the failing instance-channel test (hit its 20 s timeout) |
| 8.90 s | `TestWhisperIntegration::test_real_model_silence` |
| 6.31 s | `TestWindowsSpeechIntegration::test_real_female_voice_round_trip` |
| 5.45 s | `TestWindowsDay9Integration::test_real_persistent_speaker_silent` |
| 5.34 s | `TestWhisperIntegration::test_real_model_transcribes_spoken_name_correctly` |
| 4.09 s | `test_day5_ai::TestOllamaProvider::test_unavailable` |

The other tests run in well under 4 s each. All 6 real-engine tests ran and passed (none were skipped).

### Diagnosis of the failure (verified)
- The test starts a **child** Python process (`python -c "from karen.ui.instance import send_command ..."`). The `pythonpath = ["src"]` setting in pytest applies only to the pytest process itself, so the child relies on `karen` being importable from the venv.
- The venv contains an editable install `karen 0.1.0.dev0`. Its `.venv\Lib\site-packages\__editable__.karen-0.1.0.dev0.pth` points to **an old copy of the project in a different folder** (a "Day 5" folder under the user's Downloads), not to this project's `src`. The version also lags behind `pyproject.toml` (1.0.0).
- From the project root, `.venv\Scripts\python.exe -c "import karen"` raises `ModuleNotFoundError: No module named 'karen'`.
- A confirmation re-run, `PYTHONPATH=src .venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_final_startup.py`, gives **6 passed, 1 skipped**.
- Consequences: (a) the documented "7/7 startup tests" result depended on how the environment happened to be set up; (b) the **source-mode** launcher that `autostart.launch_command()` builds (`pythonw.exe -m karen.ui ... --home ...`) would most likely fail in this venv for the same reason. The frozen `.exe` path is unaffected. This is an inference and was not executed. Fix: `pip install -e .` from this folder, or have the child test pass `env={"PYTHONPATH": "src"}`.
- The skipped test (`test_close_button_hides_to_tray_but_turn_off_quits`) skips because Qt's `offscreen` platform reports no system tray, so **tray behaviour is never verified automatically** in this configuration. (DAILY_PROGRESS says it ran "on the real Windows display", presumably without `QT_QPA_PLATFORM=offscreen`.)

### compileall
`.venv\Scripts\python.exe -m compileall -q src` → exit 0, no output.

---

## 5. Coverage

**No coverage data exists.** `pip list` in `.venv` shows `pytest 9.2.0` but neither `coverage` nor `pytest-cov`. Per the audit rules, nothing was installed. `.gitignore` lists `.coverage` and `htmlcov/`, but those were never produced.

### Estimated module-to-test map

This is derived from `karen.*` imports in the test files and from searches for the symbols each module exports. It is an estimate of **which modules have dedicated tests**, not measured line coverage.

| Source module (lines) | Dedicated tests | Assessment |
|---|---|---|
| `config.py` (458) | day1, plus validation cases in nearly every file | good |
| `memory/database.py` (190), `conversations.py` (402), `migrations.py` (193), `preferences.py` (217) | day2_memory, day3_migrations_prefs, day7 | good |
| `governance/permissions.py` (128), `audit.py` (258) | day2_governance, used in most files | good |
| `session.py` (632) | day3_session, day5, day6, day7, day8, day9 | good |
| `ai/ollama.py` (214), `provider.py`, `errors.py`, `models.py` | day5, day6, day7 (fake HTTP server) | good, but no real-server contract test |
| `ai/orchestrator.py` (214), `context.py` (99), `prompts.py` (152) | day6 (44 tests) | good |
| `ai/cloud.py` (213) | final_features: 3 tests (request shape, error codes, consent, router fallback) | thin; **never run against the real Anthropic API** |
| `ai/vision.py` (107) | final_features: 3 tests with a fake opener | thin; no vision model is installed, so it has never run for real |
| `chat.py` (512) | day7, day8, day9, final_voice_actions (scripted CLI) | moderate to good |
| `doctor.py` (203) | day7, day8 | moderate |
| `commands.py` (107), `app.py` (123) | final_features, final_voice_actions, final_gui | moderate |
| `automation/actions.py` (462), `intents.py` (102) | final_features, final_voice_actions, final_gui | good for logic; real `os.startfile`, `webbrowser`, `LockWorkStation` and `subprocess.Popen` are **never** called by tests |
| `security/url_analyzer.py` (251) | final_features (5), final_voice_actions | moderate (heuristics; no corpus-based evaluation) |
| `documents/__init__.py` (221) | final_features (4), final_gui (1) | moderate |
| `productivity/tasks.py` (283), `__init__.py` (87) | final_features (7), final_gui (1) | moderate |
| `voice/microphone.py` (196), `recorder.py` (407) | day4, day9 (fake backend) | good for logic; real `sounddevice` capture never tested |
| `voice/_powershell.py` (140), `tts.py` (187), `stt.py` (117) | day8, plus 2 real-engine tests | good |
| `voice/whisper_stt.py` (193) | day8_whisper, plus 2 real-model tests, final_voice_actions | good |
| `voice/vad.py` (122), `speaker.py` (242), `pipeline.py` (316) | day9, day8 | good |
| `voice/__init__.py` (58): wake word (`match_wake_word`, wait loop) | final_features: 2 tests with fakes | thin; no real-microphone or false-trigger test |
| `ui/main_window.py` (**1,606**, the largest file) | final_gui 13 tests, final_startup 4 tests | **partial**: 7 pages exist (`_page_chat`, `_page_tasks`, `_page_docs`, `_page_security`, `_page_desktop`, `_page_memory`, `_page_settings`) and each gets roughly one happy-path test; about 113 functions and methods for 17 tests; wake mode, tray menu actions, threading and job cancellation are mostly untested |
| `ui/instance.py` (77) | final_startup (cross-process) | good |
| `autostart.py` (66) | final_startup (fake winreg) | good for logic; real registry not touched |
| `ui/workers.py` (76) | only indirectly through the GUI tests | indirect |
| `ui/theme.py` (69) | none | none (style only) |
| `ui/__main__.py` (140): launcher flags `--minimized`, `--quit`, `--home`, crash log | **none** | **untested** |
| `__main__.py` (53), `gui.py` (8) | none (only importability, in day1) | untested |
| Packaged build (`KAREN.spec`, `tools/build_exe.ps1`, `dist/`) | **none** | **untested automatically**; DAILY_PROGRESS records a crash found only in the frozen app |
| `tools/install_karen.ps1` (shortcuts, Run key, `-Uninstall`) | none | verified once by hand (docs) |

---

## 6. Real hardware versus fake testing

| Concern | Automated (fake) | Automated (real) | Only manual or never |
|---|---|---|---|
| Ollama / local LLM | fake `HTTPServer` (non-streaming and NDJSON streaming) | "connection refused" on port 1 | real model: manual scripts only |
| Cloud LLM (Anthropic) | fake `opener` | — | **never against the real API** (opt-in, needs a key) |
| Vision | fake `opener` | — | never (no vision model installed, per docs) |
| Microphone | fake `sounddevice` backend, scripted mic | — | `manual_microphone_test.py`, `--live`, and one user session on Day 8 (docs) |
| Speakers / TTS | `FakeRunner`, `FakeTTS`, `_FakeProc` | Zira to WAV file; persistent SAPI speaker at volume 0 | audible output: manual only |
| Windows STT | `FakeRunner` | real recognizer on a synthesised WAV | real voice: manual |
| Whisper | `FakeModel` | real `base.en` on a synthesised WAV | `small.en` (the default in `config.py` and `.env.example`) is **not** used by the automated test, which pins `base.en`; benchmarked only manually |
| Wake word "Hey KAREN" | matcher and fake loop | — | **no automated real-audio test; false-accept and false-reject rates unmeasured** |
| Registry / autostart | `FakeWinreg` | — | installer verified once by hand |
| Single instance / quit | — | real child process plus a real local pipe (unique name) | real `--quit` against a running app: manual |
| Desktop actions | injected callables | — | `manual_all_actions_check.py` |
| GUI | — | real `MainWindow`, offscreen Qt | visual layout: `manual_gui_check.py` screenshots |
| Packaged `.exe` | — | — | manual only |

---

## 7. Known bugs

### 7.1 Historical bugs found and fixed (from `docs/DAILY_PROGRESS.md`)
- **Day 4:** `AudioRecorder` did not stop the stream immediately when the duration timer ran out, and did not always close handles. Fixed: stops immediately, closes in `finally`, sets `status="error"` on `AudioValidationError`.
- **Day 5:** `test_day1_environment` failed in a Linux/Python 3.12 sandbox. That was an environment mismatch, not a product bug, but it shows these two tests are tied to this machine.
- **Day 9:** speaking immediately at a steady level inflated the calibrated noise floor, so speech was never detected. Fixed by capping the noise floor at RMS 500 (found by tests).
- **Final sprint:** long documents timed out or were silently truncated (fixed with streaming and `num_ctx=8192`). The URL analyzer scored free text as a URL, penalised punycode hyphens and an assumed scheme, and missed the typosquat `micros0ft-login` (fixed, with tests). GUI: empty or narrow bubbles, `&` mnemonics, clipped buttons, unthemed background (fixed from screenshots, no automated visual test). A background job could finish after the window closed (guarded).
- **Post-sprint:** a long Whisper hotword list made it drop spoken first words (4/24 with base, 2/24 with small, fixed to 0/24). **The frozen `.exe` closed** when the Whisper stack was first imported on a worker thread (fixed with preloading on the main thread plus `logs/crash.log`). A race in the single-instance channel lost a fast sender's message (fixed with an acknowledged protocol).
- **Day 8 known limitation:** the built-in Windows STT hears "Karen" as "care and" (confidence about 0.55–0.68). Whisper was adopted because of this.

Historical pass counts (from docs): 56 (Day 3), 66 (Day 4), 85 (Day 5), 129 (Day 6), 164 (Day 7), 199 then 211 (Day 8), 246 (Day 9), 293 (sprint end), 305 (voice-actions upgrade), plus 7 startup tests, which gives 312. That matches the 312 counted in this audit.

### 7.2 Current failures
- **`test_final_startup.py::TestInstanceChannel::test_show_and_quit_commands`: fails.** The child process cannot import `karen` because of the stale editable install (details in section 4). The product code is not at fault, but it exposes a **packaging and environment bug**: the venv does not actually have this project installed, which threatens the source-mode autostart command.
- **Docs drift:** `whisper_stt.py`'s module docstring says the default is `models/whisper/base.en`, but `config.py` defaults to `models/whisper/small.en` (`MODEL_PREFERENCE = ("small.en", "base.en")`).
- No other failures.

---

## 8. Missing tests and untested areas (specific)

1. **Packaged executable.** There is no smoke test that builds `dist/KAREN.exe` and launches, pings and quits it. The worst post-sprint defect (frozen app crash on the Whisper import) was only reachable in the frozen build.
2. **GUI depth.** `main_window.py` (1,606 lines) has 17 tests in total. Untested: wake mode toggling end to end, the tray menu "Stop listening" and "Show" paths, worker-thread cancellation and races (the "job finishes after window close" bug), error banners per page, Settings validation of bad values, long-conversation rendering, and keyboard shortcuts. There are no visual or regression screenshots in the automated suite.
3. **Launcher entry points.** `ui/__main__.py` (`--minimized`, `--quit`, `--home`, crash logging), `karen/__main__.py` (`--doctor` CLI wiring) and `gui.py` have no tests.
4. **Wake word with real audio.** There is no recorded-audio corpus test of "Hey KAREN" detection, false triggers (TV, other names) or latency. CPU and battery cost of always-on listening is not measured.
5. **Real microphone path.** Real `sounddevice` streams (device hot-unplug, exclusive-mode conflicts, sample-rate negotiation) are only checked through fakes.
6. **Cloud provider.** `AnthropicProvider` has never been exercised against the real API: no contract test, no recorded-response fixture, and no test for streaming, rate limits or the model ID. Redaction is tested only on synthetic strings.
7. **Ollama contract drift.** The fake server encodes assumptions about Ollama's API. Nothing checks those assumptions against a real Ollama version (for example an opt-in `KAREN_LIVE_TESTS=1` marker).
8. **Whisper `small.en`.** The model the docs say is used for accuracy is not covered by an automated test (only `base.en` is). There is no word-error-rate regression gate; the benchmark is manual.
9. **Real side-effect actions.** `os.startfile`, `webbrowser.open`, `LockWorkStation`, `subprocess.Popen` of approved apps, and notes written to the real Documents folder are covered only by `manual_all_actions_check.py`.
10. **Security.** There is no fuzzing of the intent parser, the path sandbox (junctions, UNC paths, `..`, 8.3 short names), the URL analyzer (no labelled corpus), or document prompt-injection beyond one test. There is no test of the named-pipe ACL ("user-only") from another user account.
11. **Migrations on real-shaped data.** Migrations are tested on fresh temporary databases. There is no upgrade test from a populated V1 or V2 database snapshot, and none of WAL or crash recovery.
12. **Concurrency and performance.** There are no timing budgets in CI (time to first token, time to first spoken word). Performance figures exist only in DAILY_PROGRESS prose.
13. **Installer.** `tools/install_karen.ps1` (shortcuts, Run key, `-Uninstall`) has no test.
14. **Machine-bound tests.** `test_day1_environment` asserts Python 3.11 and the exact `.venv` path, so the suite cannot pass on a CI runner or a contributor machine as written.

---

## 9. Quality tooling gaps

| Tool / practice | State |
|---|---|
| Version control | **No `.git` repository.** Day 1 notes "Initialize Git repository … if desired"; it never happened. There is no history, blame, or bisect. |
| CI | None (no GitHub Actions, Azure Pipelines, tox or nox). |
| Coverage | Not installed, never measured. |
| Lint | None installed or configured. The source still carries `# noqa: BLE001` / `N802` comments (28 `BLE001` in `src/`), which suggests ruff-style rules were followed informally, but nothing enforces them. |
| Type checking | None (no mypy or pyright config). Type hints are used extensively, so adoption would be cheap. |
| Formatting | None configured. |
| Pre-commit hooks | None. |
| Test markers | None. Real-engine tests are gated only by runtime probes; there is no `-m "not hardware"` or an equivalent environment switch. |
| `compileall -q src` | Passed (exit 0). |
| Dependency pinning | `pyproject.toml` uses `>=` ranges only; there is no lock file or `requirements*.txt`. |
| Broad exception handlers | 37 `except Exception` in `src/` (28 annotated `noqa: BLE001`). Most are deliberate best-effort cleanup paths (`speaker.py`, `recorder.py`, `main_window.py:1577`, `session.py:615`), but they can hide failures and are not covered by tests. |
| TODO / FIXME / XXX / `NotImplementedError` in `src/` | None. The only `NotImplementedError` occurrences are in test fakes (`test_day8_voice.py:299`, `test_day9_handsfree.py:424`). The bare `pass` statements in `src/` are all inside `except` cleanup blocks or the no-op `abort()` of a speech backend (`speaker.py:60,63`), not unfinished stubs. |

### Recommendations for 2.0
1. `git init` on day 0, and add CI (Windows runner) that runs the fake-only suite.
2. Add `pytest-cov` and gate on a coverage floor per package. Expect `ui/` to come out lowest.
3. Add ruff and mypy (or pyright) to `pyproject.toml`, plus pre-commit.
4. Introduce pytest markers `hardware`, `live_llm`, `cloud`, `gui`, `audio_out` and an env-var opt-in, and make `test_day1_environment` machine-independent.
5. Turn the manual scripts into opt-in marked tests with machine-readable results, and add a packaged-exe smoke test.
6. Reorganise tests by module (`tests/unit/<package>/…`, `tests/integration/…`) instead of by build day.

---

## 10. Files worth reading directly
- `tests/test_final_features.py`: the widest single file; shows how every final-sprint subsystem is injected and governed.
- `tests/test_final_gui.py` and `tests/test_final_startup.py`: how the real `MainWindow` is driven offscreen, the tray and turn-off semantics, and the cross-process single-instance protocol.
- `tests/test_day9_handsfree.py`: VAD, streaming speech and the `PowerShellSpeechServer` line protocol. This is the core of the real-time voice loop.
- `tests/test_day5_ai.py` and `tests/test_day7_assistant_loop.py`: the fake Ollama servers. They define the assumed Ollama API contract.
- `tests/manual_all_actions_check.py`: the only exercise of real desktop side effects.
