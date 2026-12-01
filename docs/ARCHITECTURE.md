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
| `karen.ui` | Windows 11 desktop UI, tray controls, manual mic trigger | Boundary created |
| `karen.voice` | Audio capture, `"Hey KAREN"` wake-word detection, STT, female TTS | Boundary created *(not operational)* |
| `karen.ai` | Ollama local adapter, cloud adapters, `auto`/`local`/`cloud` router | Boundary created |
| `karen.memory` | SQLite `DatabaseManager`, schema migrations, `ConversationMemory`, `PreferenceStore` | Implemented & tested (Days 2-3) |
| `karen.automation` | Windows 11 app/window/file automation handlers | Boundary created |
| `karen.security` | Defensive cybersecurity analysis, log/IOC/posture inspection | Boundary created |
| `karen.documents` | Local document parsing, indexing, and summarization | Boundary created |
| `karen.productivity` | Tasks, reminders, notes, and daily briefing workflows | Boundary created |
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
