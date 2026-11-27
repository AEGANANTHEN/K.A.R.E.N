# KAREN

**KAREN** is a hybrid online/offline desktop AI assistant being built for **Windows 11** in **Python 3.11** over a **35-day** delivery roadmap.

> **Current Status (Day 1):** Foundation, `.venv` setup, modular package skeleton, centralized configuration, and project documentation. Voice synthesis, wake-word detection, AI routing, and Windows automation modules are **not yet implemented**—settings such as `preferred_voice = female` and `wake_word = Hey KAREN` are configuration preferences only.

## Target Identity
- **Name:** KAREN
- **Personality:** Balanced, friendly, intelligent, professional
- **Preferred Voice:** Female *(preference only; TTS not yet implemented)*
- **Activation:** Manual microphone activation and `"Hey KAREN"` wake-word *(preference only; not yet implemented)*
- **Platform:** Windows 11
- **Connectivity:** Hybrid online/offline (`ai_mode = auto`)
- **Language:** Python 3.11

## Project Layout
```text
KAREN/
├── .env.example                 # Template environment configuration (no real credentials)
├── .gitignore                   # Excludes .venv, .env, caches, local DBs, models, build artifacts
├── pyproject.toml               # Python 3.11 project metadata
├── README.md
├── docs/
│   ├── ARCHITECTURE.md          # Modular system architecture
│   ├── DAILY_PROGRESS.md        # Daily engineering log
│   └── DEVELOPMENT_ROADMAP.md   # 35-day milestone roadmap
├── src/karen/
│   ├── __init__.py
│   ├── __main__.py              # Configuration/status inspection CLI
│   ├── config.py                # Centralized dataclass & env configuration
│   ├── ui/                      # Desktop UI boundary
│   ├── voice/                   # Voice capture, wake-word, STT/TTS boundary
│   ├── ai/                      # Local/cloud AI providers & model routing boundary
│   ├── memory/                  # Persistent SQLite memory boundary
│   ├── automation/              # Windows 11 automation boundary
│   ├── security/                # Cybersecurity analysis boundary
│   ├── documents/               # Document intelligence boundary
│   ├── productivity/            # Productivity workflows boundary
│   └── governance/              # Permissions & audit logging boundary
└── tests/
    └── test_day1_environment.py # Day 1 environment & configuration tests
```

## Quick Start (PowerShell)
1. Activate the project virtual environment:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
2. Inspect the active configuration summary:
   ```powershell
   $env:PYTHONPATH = "src"
   python -m karen
   ```
3. Run the Day 1 verification tests:
   ```powershell
   python -m unittest discover -s tests -v
   ```
4. Optional: copy `.env.example` to `.env` for local overrides (never commit `.env`).

## Documentation
- [Architecture](docs/ARCHITECTURE.md)
- [Development Roadmap (35 Days)](docs/DEVELOPMENT_ROADMAP.md)
- [Daily Progress Log](docs/DAILY_PROGRESS.md)
