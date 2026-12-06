# KAREN — Dependencies, Python Version and Build Configuration

Sources inspected: `pyproject.toml`, `KAREN.spec`, `tools/build_exe.ps1`, `tools/install_karen.ps1`,
`src/karen.egg-info/requires.txt`, the import statements in `src/karen/**/*.py`, and `pip list` run inside the
project `.venv` on 2026-12-06. There is **no** `requirements.txt`, lock file, `setup.py`, `package.json` or other
manifest. `pyproject.toml` is the only dependency manifest.

## 1. Python version

| Item | Value | Evidence |
| --- | --- | --- |
| Declared range | `>=3.11,<3.12` | `pyproject.toml` `[project] requires-python` |
| Interpreter in `.venv` | Python **3.11.5** | `.venv\Scripts\python.exe --version` |
| Platform | Windows 11 only in practice | `winreg` (`autostart.py:43`), `ctypes` `LockWorkStation` (`automation/actions.py:460`), PowerShell + System.Speech (`voice/_powershell.py`), `.exe` names in the app allowlist |
| Tests pinned to the venv | `tests/test_day1_environment.py` asserts Python 3.11 and that it runs inside the project venv | file contents |

## 2. Declared dependencies (`pyproject.toml`)

```toml
[project]
name = "karen"
version = "1.0.0"
requires-python = ">=3.11,<3.12"
dependencies = ["sounddevice>=0.5.0"]

[project.optional-dependencies]
whisper = ["faster-whisper>=1.2"]
gui     = ["PySide6-Essentials>=6.7", "pypdf>=4.0"]
build   = ["pyinstaller>=6.0"]

[project.scripts]
karen      = "karen.__main__:main"
karen-chat = "karen.chat:main"

[project.gui-scripts]
karen-gui  = "karen.ui.__main__:main"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths  = ["tests"]
```

Build backend: `setuptools>=68.0` (`setuptools.build_meta`).

Note: `pytest` is installed in the venv but is **not declared** anywhere (there is no `dev`/`test` extra).
There is no linter, formatter or type-checker configuration (no ruff/flake8/mypy/black sections).

## 3. Third-party packages actually imported by the source

| Package | Installed version | Declared? | Where imported | Purpose |
| --- | --- | --- | --- | --- |
| `sounddevice` (PortAudio via `cffi`) | 0.5.6 | core | `voice/microphone.py:38` (lazy) | Microphone discovery and raw 16 kHz capture |
| `PySide6-Essentials` (+ `shiboken6`) | 6.12.1 | `gui` | `ui/main_window.py`, `ui/workers.py`, `ui/instance.py` (QtNetwork `QLocalServer`/`QLocalSocket`), `ui/__main__.py` | Desktop UI, tray, thread pool, single-instance pipe |
| `pypdf` | 7.2.0 | `gui` | `documents/__init__.py:49` (lazy) | PDF text extraction |
| `faster-whisper` | 1.2.1 | `whisper` | `voice/whisper_stt.py:135` (lazy; availability checked with `importlib.util.find_spec`, line 41–43) | Offline speech-to-text |
| `numpy` | 2.4.6 | transitive (faster-whisper) | `voice/whisper_stt.py:102` (lazy) | Audio loudness normalisation before Whisper |
| `pyinstaller` | 6.22.3 | `build` | build scripts only | Windows executable |

Packages pulled in transitively by faster-whisper (installed, not imported directly by KAREN): `ctranslate2 4.9.2`,
`onnxruntime 1.32.0` (Silero VAD), `av 18.1.1` (FFmpeg), `tokenizers 0.23.3`, `huggingface_hub 2.6.0`,
`hf-xet`, `httpx2`/`httpcore2 2.18.0`, `anyio`, `h11`, `filelock`, `fsspec`, `tqdm`, `protobuf`, `flatbuffers`,
`PyYAML`, `truststore`, `click`, `colorama`, `packaging`, `typing_extensions`, `idna`.
PyInstaller support: `altgraph`, `pefile`, `pywin32-ctypes`, `pyinstaller-hooks-contrib`.
Test: `pytest 9.2.0`, `pluggy`, `iniconfig`, `Pygments`.

Installed-metadata inconsistency: `pip list` shows **`karen==0.1.0.dev0`** while `pyproject.toml` says `1.0.0`. The
editable install metadata (`src/karen.egg-info`) is stale and was not reinstalled after the version bump.

## 4. Standard library usage (notable)

`sqlite3` (storage), `urllib.request` (Ollama, Anthropic and Safe Browsing HTTP; **no** `requests`/`httpx`/SDK
dependency), `socket` (timeouts in `ai/ollama.py`), `subprocess` (PowerShell speech, app launching), `threading` /
`queue` (recorder, speaker, workers), `wave` / `array` (WAV I/O and pure-Python VAD), `zipfile` + `xml` (DOCX
parsing), `ipaddress` (URL analysis), `webbrowser` (open website / web search, `automation/actions.py:27`),
`ctypes` (`LockWorkStation`), `winreg` (auto-start Run key), `getpass` (per-user pipe name), `faulthandler`
(crash diagnostics in `ui/__main__.py`), `argparse`, `json`, `base64`, `re`, `unicodedata`, `logging`.

## 5. External (non-Python) runtime requirements

| Requirement | Required? | Notes |
| --- | --- | --- |
| **Ollama** service at `http://localhost:11434` | Yes, for AI chat | Not bundled. Default model `llama3.2:3b` (`config.py:96`, `:336`). Older Day 1–5 docs mention `llama3.1:8b`, which is no longer the default |
| Whisper model folders `models/whisper/small.en` (~464 MB) and `base.en` (~141 MB) | Optional | Downloaded manually once; `local_files_only` at runtime. Falls back to Windows STT if missing |
| Windows PowerShell 5.1 + .NET `System.Speech` | Yes, for TTS (and Windows STT fallback) | Female voice "Microsoft Zira Desktop" |
| Microphone / speakers | Optional | Voice features only |
| Anthropic API key | Optional, off by default | Requires `KAREN_CLOUD_ENABLED=true` |
| Google Safe Browsing API key | Optional, off by default | Requires `KAREN_REPUTATION_ENABLED=true` |
| Local Ollama vision model (e.g. `moondream`) | Optional | Not installed on the dev machine, so the feature is inactive |

## 6. Configuration surface

All runtime settings are environment variables (`KAREN_*`), loaded with precedence **process environment > `.env`
file > built-in defaults** by `karen.config.load_config()`. `.env.example` (117 lines) documents every variable
(identity, AI mode, Ollama, cloud keys, DB path, logging, audio, conversation limits, speech, Whisper, VAD, voice
confirmation, cloud opt-in, vision, URL reputation, allowed folders). The GUI Settings page rewrites selected keys
in `.env` and preserves the other lines. See `ARCHITECTURE.md` for the load sequence.

## 7. Build and packaging

### Editable dev install
```powershell
.\.venv\Scripts\Activate.ps1
pip install -e ".[gui,whisper]"
```

### Windows executable: `tools/build_exe.ps1`
PyInstaller **one-folder**, `--windowed` build of `src/karen/gui.py` named `KAREN`:
- `--paths src`, `--hidden-import karen.ui.main_window`
- `--collect-data faster_whisper` (includes `silero_vad_v6.onnx`), `--collect-binaries ctranslate2`
- `--add-data ".env.example;."`
- Excludes `tkinter`, `pytest`, `_pytest`, `pygments`, `IPython`, `matplotlib`
- `-IncludeWhisperModel` copies `models/whisper/{small.en,base.en}` next to the exe
- Output: `dist\KAREN\KAREN.exe`. **The `dist/` folder is ~940 MB**, mostly Qt and the CTranslate2/ONNX/FFmpeg
  native libraries plus bundled Whisper weights. Ollama and its model are not bundled.
- At runtime the frozen app keeps `.env`, `data\karen.db` and `logs\` in `%LOCALAPPDATA%\KAREN` (`app_home()` in `app.py`).

`KAREN.spec` is the generated spec and mirrors these options (`upx=True`, `console=False`).

### Per-user installation: `tools/install_karen.ps1`
This is not an installer package. It creates Desktop and Start Menu shortcuts that run `.venv\Scripts\pythonw.exe -m karen.ui`
(the **venv**, not the exe): "KAREN" (`--home <root>`) and "Turn off KAREN" (`--quit`). It renders `assets/karen.ico`
from the Qt UI code, and adds the HKCU Run key `KAREN` → `pythonw -m karen.ui --minimized --home <root>` unless
`-NoAutoStart`. `-Uninstall` removes them. No MSI/MSIX, code signing, or auto-update.

### Other tools
- `tools/check_ollama.ps1`: read-only Ollama/hardware inspection.
- `tools/report_pdf.py`: stdlib-only PDF writer used by `generate_day*_report.py` / `generate_final_reports.py`.
- `tools/make_diagrams.py`: generates `docs/diagrams/*`.

## 8. Disk footprint (2026-12-06)

| Folder | Size | In audit? |
| --- | --- | --- |
| `dist/` | ~940 MB | No (build output) |
| `models/` | ~605 MB | No (Whisper weights) |
| `.venv/` | ~557 MB | No |
| `build/` | ~31 MB | No |
| Source, tests, docs, tools | ~4.5 MB | Described |
