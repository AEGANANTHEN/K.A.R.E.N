# KAREN Architecture

## Design Principles
1. **Local-first, hybrid-capable:** Operate offline with local models when disconnected or privacy-sensitive, and route to cloud models when online and configured (`ai_mode = auto`).
2. **Strict governance boundary:** Side-effecting actions (Windows automation, file modifications, security remediation) must pass through centralized permission checks and audit logging (`karen.governance`) before execution.
3. **Modular `src/` package layout:** Clear domain boundaries under `src/karen/` so UI, voice, AI routing, storage, and capability domains evolve independently and remain testable.
4. **Centralized typed configuration:** `karen.config` loads defaults, optional `.env` overrides, and OS environment variables without scattering magic strings across modules.

## Subsystem Map

| Package | Responsibility | Day 1 Status |
| --- | --- | --- |
| `karen.config` | Typed configuration dataclasses, `.env` loader, logging setup | Implemented & tested |
| `karen.ui` | Windows 11 desktop UI, tray controls, manual mic trigger | Boundary created |
| `karen.voice` | Audio capture, `"Hey KAREN"` wake-word detection, STT, female TTS | Boundary created *(not operational)* |
| `karen.ai` | Ollama local adapter, cloud adapters, `auto`/`local`/`cloud` router | Boundary created |
| `karen.memory` | SQLite persistent memory, conversation history, preference store | Boundary created |
| `karen.automation` | Windows 11 app/window/file automation handlers | Boundary created |
| `karen.security` | Defensive cybersecurity analysis, log/IOC/posture inspection | Boundary created |
| `karen.documents` | Local document parsing, indexing, and summarization | Boundary created |
| `karen.productivity` | Tasks, reminders, notes, and daily briefing workflows | Boundary created |
| `karen.governance` | Capability permissions, confirmation gates, audit logging | Boundary created |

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
