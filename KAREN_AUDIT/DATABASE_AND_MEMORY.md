# KAREN 1.0 — Database and Memory (audit)

Derived from source only: `src/karen/memory/*`, `src/karen/governance/audit.py`, `src/karen/productivity/*`,
`src/karen/session.py`, `src/karen/ai/context.py`, `src/karen/ai/orchestrator.py`, `src/karen/ai/prompts.py`,
`src/karen/doctor.py`, `src/karen/ui/main_window.py`. The live database (`data/karen.db`) and its backup were **not
opened**; the schema below is reconstructed from the `CREATE` statements in code. Paths are relative to `src/karen/`.

---

## 1. SQLite setup

### 1.1 `DatabaseManager` (memory/database.py:74-190)
* Target: `KarenConfig.database.path` (default `Path("data/karen.db")`, env `KAREN_DB_PATH`), resolved by
  `_resolve_db_path` (lines 60-71). Relative paths are joined to `base_dir` only if one is passed; the app never passes
  one (`DatabaseManager.from_config(cfg)`, session.py:192), so the path is **relative to the process working
  directory**. `":memory:"` is supported (tests).
* `_open_connection()` (lines 113-137): creates the parent directory, `sqlite3.connect(str(path), timeout=30.0)`
  (default `isolation_level` → Python's implicit transactions; default `check_same_thread=True`),
  `row_factory = sqlite3.Row`, then on **every** connection `PRAGMA foreign_keys = ON;` and (file DBs)
  `PRAGMA journal_mode = WAL;`.
  No other pragmas: no `synchronous`, `busy_timeout` (the connect `timeout` plays that role), `cache_size`,
  `temp_store`, `mmap_size`, `user_version`, `auto_vacuum`, or `wal_autocheckpoint` tuning.
* `session()` context manager (lines 139-163) — the only access pattern:
  * File DB: **opens a fresh connection per call**, yields it, `commit()` on success, `rollback()` on any exception
    (sqlite errors re-raised as `DatabaseError`), and **closes it in `finally`**.
  * `:memory:` DB: one cached connection (`_memory_conn`) reused for the manager's lifetime.
* `initialize()` runs `executescript(SCHEMA_SQL)` (V0/V1 base tables); `ensure_initialized()` does it once per
  manager (flag `_initialized`). Nearly every helper in `conversations.py` / `preferences.py` / `audit.py` calls
  `ensure_initialized()` first; `productivity/tasks.py` does not (relies on `migrate()` having run).
* `close()` only closes the in-memory connection; for file DBs there is nothing to close.

### 1.2 Thread usage
* Because each operation opens and closes its own connection, connections are never shared across threads in the file
  mode, so the GUI thread and `QThreadPool` workers can all use the same `DatabaseManager` safely. Concurrency relies
  on WAL (readers don't block the writer) and the 30 s connect timeout for writer-writer contention.
* `:memory:` mode would break if used from two threads (connection created on the first thread, `check_same_thread`).
* Cost: every logical operation pays connect + 2 PRAGMAs + close. One GUI AI turn touches the DB roughly 12+ times
  (get/create conversation, 3-4 permission audits, history read, `save_exchange`, history re-read, `process_turn`
  audit, `preferences.all()`, `get_schema_version` ×2 internal sessions), followed by `refresh_conversations()` which
  runs 1 + 50 sessions (`list_conversations(limit=50)` calls `count_messages` per row — N+1, session.py:525-536),
  all on the GUI thread.

---

## 2. Schema (exact, from code)

### 2.1 Base schema — `SCHEMA_SQL` (memory/database.py:18-57), stamped as version 1

```sql
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    category TEXT NOT NULL,
    action TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('allowed', 'denied', 'pending_confirmation')),
    actor TEXT NOT NULL DEFAULT 'system',
    target TEXT,
    reason TEXT
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation_id_id ON messages (conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_conversations_updated_at   ON conversations (updated_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_audit_events_timestamp     ON audit_events (timestamp DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_audit_events_category_decision ON audit_events (category, decision);
```

### 2.2 `schema_migrations` — V1 stamp (memory/migrations.py:35-40)
```sql
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
```

### 2.3 `user_preferences` — V2 (migrations.py:43-50)
```sql
CREATE TABLE IF NOT EXISTS user_preferences (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_preferences_key ON user_preferences (key);   -- redundant with the PK index
```

### 2.4 `tasks`, `reminders` — V3 (migrations.py:53-76)
```sql
CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,
    notes        TEXT NOT NULL DEFAULT '',
    priority     TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low', 'normal', 'high')),
    status       TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done')),
    due_at       TEXT,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status_due ON tasks (status, due_at);

CREATE TABLE IF NOT EXISTS reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    message    TEXT NOT NULL,
    remind_at  TEXT NOT NULL,
    task_id    INTEGER REFERENCES tasks (id) ON DELETE SET NULL,
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'fired', 'dismissed')),
    created_at TEXT NOT NULL,
    fired_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_reminders_status_time ON reminders (status, remind_at);
```

No other `CREATE TABLE` exists in `src/karen` (searched for `CREATE`); governance and productivity do not define their
own DDL beyond V3. `sqlite_sequence` exists implicitly because of `AUTOINCREMENT`.

### 2.5 Data conventions
* All timestamps are `TEXT` ISO-8601 in UTC: conversations/messages/preferences/audit use
  `datetime.now(timezone.utc).isoformat()` (microseconds, `+00:00`); tasks/reminders use `isoformat(timespec="seconds")`
  after converting to UTC (productivity/tasks.py:28-33). Ordering/comparisons are lexicographic string comparisons
  (valid because all values share the same UTC format).
* Both rows of an exchange share one `created_at` (conversations.py:196-211); message order relies on `id`.
* Role `'system'` is allowed by the CHECK but never written by current code paths.
* No `STRICT` tables, no `WITHOUT ROWID`, no FTS, no JSON columns, no triggers, no views.
* Validation limits in code (not in DDL): conversation title non-empty (memory) and ≤200 chars after cleaning
  (session.py:548-554), auto-title ≤60 chars (session.py:45-57); message content non-empty; user message ≤
  `KAREN_MAX_USER_MESSAGE_CHARS` (4000), stored reply ≤ `KAREN_MAX_RESPONSE_CHARS` (8000, truncated with a note);
  preference key ≤64 chars `[A-Za-z0-9_.-]`, value ≤1024 (preferences.py:32-77); task title / reminder message ≤200,
  notes ≤2000 (tasks.py:16-17, 40-49); audit `target`/`reason` scrubbed and ≤300 chars (governance/audit.py:87-104).

---

## 3. Migration engine (memory/migrations.py)

* `CURRENT_SCHEMA_VERSION = 3` (line 23). Plan `_MIGRATIONS = [(1, V1_STAMP), (2, V2), (3, V3)]` (lines 79-83).
* `migrate(db)` (lines 146-179):
  1. `db.ensure_initialized()` — always creates the base tables first (so a fresh DB and a "Day 2" DB both have them).
  2. `current = get_schema_version(db)` — `MAX(version)` from `schema_migrations`, or 0 if the table is absent.
  3. For each `(version, sql)` with `version > current`: open one `session()`, `BEGIN` if not already in a
     transaction, split the SQL on `;` (`_split_sql_statements`, strips `--` comment lines — naive: a `;` inside a
     string literal would break it), execute each statement, `INSERT OR REPLACE INTO schema_migrations`. Any exception →
     rollback (by `session()`) → `MigrationError("Migration to version N failed")`. DDL is transactional in SQLite, so a
     failed step leaves the previous version.
  4. Returns the new version.
* Called once per process by `AssistantSession.create` (session.py:195-198). `MigrationError` → `SessionError` → GUI
  startup error box.
* Forward-only: no down-migrations, no checksums, no detection of a DB *newer* than the code (doctor reports it as FAIL,
  doctor.py:65-72, but `migrate()` simply skips everything and the app runs against it).
* `get_migration_history(db)` lists applied versions.

| Version | Content | Introduced |
|---|---|---|
| (base) | `conversations`, `messages`, `audit_events` + 4 indexes via `SCHEMA_SQL` | Day 2 |
| V1 | `schema_migrations` table (stamp) | Day 3 |
| V2 | `user_preferences` + redundant key index | Day 3 |
| V3 | `tasks`, `reminders` + 2 indexes | Final sprint |

---

## 4. Conversation storage API (memory/conversations.py)

Module-level functions (all take a `DatabaseManager`, validate ids/limits, use parameterised SQL) wrapped 1:1 by the
`ConversationMemory` façade (lines 359-402). Dataclasses `Conversation(id, title, created_at, updated_at)` and
`Message(id, conversation_id, role, content, created_at)` (frozen, slots).

| Function | SQL behaviour |
|---|---|
| `create_conversation(db, title=None)` (90-111) | INSERT; `None` title → "New Conversation". |
| `get_conversation(db, id)` (114-136) | SELECT by id → `Conversation` or `None`. |
| `save_message(db, id, role, content)` (139-179) | Existence check → INSERT message → UPDATE `updated_at`; raises `ConversationNotFoundError`. Only used by the no-AI legacy path. |
| `save_exchange(db, id, user, assistant)` (182-218) | One transaction: existence check, two INSERTs (user, assistant), UPDATE `updated_at`. Used by the orchestrator for every successful AI turn. |
| `get_conversation_history(db, id, *, limit=None)` (221-275) | Existence check; all rows `ORDER BY id`, or the newest `limit` rows (sub-select DESC LIMIT, re-sorted ASC). |
| `get_recent_conversations(db, limit=20)` (278-306) | `ORDER BY updated_at DESC, id DESC LIMIT ?` (index-backed). |
| `rename_conversation(db, id, title)` (309-332) | UPDATE title + `updated_at` (renaming moves it to the top of "recent"). |
| `count_messages(db, id)` (335-343) | `COUNT(*)` per conversation. |
| `delete_conversation(db, id)` (346-356) | `DELETE FROM conversations` → messages removed by `ON DELETE CASCADE` (requires the per-connection `foreign_keys=ON`, which `_open_connection` sets). |

Governed wrappers in `AssistantSession` (session.py:511-578): `list_conversations(limit)` → `ConversationSummary`
(adds `message_count` via N+1 `count_messages`), `open_conversation(id)` (returns last `max_history_messages`),
`rename_conversation` (cleans via `ai.prompts.clean_text`, 1-200 chars), `delete_conversation(id, confirmed=)`
(unconfirmed → audited `pending_confirmation` and refused). Each evaluates a `memory.*` permission, which writes an audit
row. There is no search, no pagination offset, no export, no archive/pin, no per-message delete/edit API.
"Titles": auto-generated from the first user message (`make_conversation_title`, session.py:48-57), never
LLM-generated or updated later.

Callers that bypass the session: `MainWindow.open_selected_conversation` loads the **full** history with
`app.session.memory.get_conversation_history(cid)` (no limit) and renders one bubble per message (main_window.py:485-487);
`ChatApp.cmd_history` likewise (chat.py:139-140).

---

## 5. Preferences store (memory/preferences.py)

* Functions `set_preference` (UPSERT via `ON CONFLICT(key) DO UPDATE`), `get_preference`, `get_preference_record`,
  `delete_preference`, `get_all_preferences`, `seed_defaults(defaults, overwrite=False)` and the `PreferenceStore`
  façade (lines 191-217).
* `DEFAULT_PREFERENCES` (lines 23-30): `assistant_name=KAREN, personality=balanced, preferred_voice=female,
  activation_mode=both, wake_word=Hey KAREN, ai_mode=auto` — seeded at every startup if missing
  (`seed_defaults` does a get + set per key = up to 12 DB sessions).
* **The stored preferences are not consumed by any behaviour.** All runtime settings come from `KarenConfig`
  (`.env`/environment). `AssistantSession` only snapshots `preferences.all()` into `ResponseContext.preferences`
  (session.py:382, 489), which no UI reads; `PromptManager.system_prompt` uses `config.personality` and
  `config.conversation.user_profile` (ai/prompts.py:113-128). The GUI Settings page writes `.env`, not this table.
  `AssistantSession.set_preference` exists (session.py:588-598) but has no caller in the files read.

---

## 6. How LLM context is selected

Pipeline per turn (ai/orchestrator.py:216-264, ai/context.py:46-99):
1. Load the newest `KAREN_MAX_HISTORY_MESSAGES` (default 20, ≤500) rows of the **current conversation only**
   (`memory.read` permission must be allowed, otherwise no history). The current message is not yet stored, so it
   cannot appear twice.
2. `ContextBuilder.build(history, reserved_chars=len(system_prompt)+len(user_text))`:
   keep only `user`/`assistant` rows with non-blank content → sort by id → collapse consecutive duplicates (same role +
   same stripped text) → take the last `max_history_messages` → walk newest→oldest adding whole messages while the
   running total ≤ `KAREN_MAX_CONTEXT_CHARS` (12000) minus reserved chars; the first message that does not fit stops the
   walk (no partial messages) → drop leading `assistant` turns.
   Budget is in **characters**, not tokens; Ollama `num_ctx` (8192 tokens) is configured separately.
3. Messages sent: `[system, *window, user]`. System prompt = identity + optional user profile
   (`KAREN_USER_PROFILE`) + personality style + response instructions + safety instructions + optional
   `KAREN_SYSTEM_PROMPT_EXTRA` (prompts.py:113-128). It contains no date/time, no tasks/reminders, no preferences, and
   nothing from other conversations.
4. `AIResult.context_truncated` → session warning "Older conversation history was left out…" (not displayed by the GUI).

Documents (`karen.documents`) use a separate, non-persistent keyword retrieval over in-memory chunks
(`chunk_text`/`select_relevant`, documents/__init__.py:136-175, `context_chars=7000`); document text is never stored
in the DB.

---

## 7. `audit_events`

* Written by `AuditLogger.record_event(category, action, decision, *, actor="system", target=None, reason=None)`
  (governance/audit.py:124-181): validates category ∈ `system, config, memory, ai, voice, ui, automation, security,
  documents, productivity` and decision ∈ the CHECK set; `target`/`reason` pass through `sanitize_audit_text`
  (collapse whitespace, redact `api_key=…`/`password:`/`token=` style pairs, `Bearer …`, `sk-…`, `AIza…`, `gh*_…`,
  `github_pat_…`, `xox*-…`, cap 300 chars); also logs to the `karen.governance` logger.
* `PermissionPolicy.evaluate` (governance/permissions.py:76-128) **always** writes one row per evaluation (static rule
  tables: denied set, `automation` category → pending, confirmation set, allowed set, default pending).
* Read APIs: `get_recent_events(limit=50, category=, decision=)` (`ORDER BY id DESC`), `count_events(...)`.
  GUI "Memory & Audit" page shows the latest 200 (main_window.py:1351).
* Typical rows per GUI AI turn: `memory.create_conversation` (new only), `memory.save_message`, `memory.read`,
  `ai.generate`, `memory.process_turn`; plus `ai.cloud_request` when routed to Anthropic; voice turns add
  `voice.record_audio`, `voice.transcribe`, transcription stats, `voice.speak`; wake detections `voice.wake_word`.
* Content: ids/targets like `conversation:12`, `task:3`, `action:open_app`, `domain:example.com`, `.env`, and reason
  strings (key names for settings saves, provider/model, counts). Message text, titles, task titles and reminder text
  are not written by the code paths read.
* **No retention:** no code deletes or rotates `audit_events`; the table grows forever. No tamper-evidence (plain rows,
  any process can UPDATE/DELETE).

---

## 8. Tasks and reminders (productivity/)

* `TaskStore` (tasks.py:88-150): `add`, `get`, `list(status)` ordered `status='done'`, priority (high→low),
  `due_at IS NULL`, `due_at`, `id`; `update` (title/notes/priority/due), `set_done`, `delete`.
* `ReminderStore` (tasks.py:153-205): `add`, `get`, `list(include_done)`, `due(now)` (`status='pending' AND
  remind_at <= now`), `mark_fired` (guarded `AND status='pending'`), `snooze` (1 min–24 h), `delete`. Status
  `'dismissed'` exists in the CHECK but no code sets it. `task_id` link exists but no UI sets it.
* `ProductivityService` (productivity/__init__.py:26-83) gates every write with `policy.evaluate("productivity",
  "write")` (allowed + audited, ids only). `pop_due_reminders()` = `due()` then `mark_fired()` per row in separate
  sessions (not atomic; two KAREN processes — e.g. CLI and GUI on the same DB — could both fire a reminder).
* Firing: GUI polls every 15 s (`check_reminders`, main_window.py:1048-1060: chat note, tray balloon, optional speech,
  `QApplication.alert`); CLI checks once at start. Reminders only fire while KAREN runs; overdue ones fire on the next
  poll after start. No OS-level scheduled notification.
* Natural time parsing `parse_when` (tasks.py:217-251): `in N s/m/h/d`, `[today|tomorrow] [at] H[:MM] [am|pm]`
  (bare time → next occurrence), or ISO; result stored as UTC.
* `daily_briefing` (tasks.py:254-283): deterministic text (no AI).

---

## 9. Memory capabilities: present vs absent (verified by code search)

| Capability | Status |
|---|---|
| Per-conversation chat history persisted, continue/rename/delete conversations | Implemented |
| Bounded recent-history context window (count + char budget, dedupe) | Implemented (`ContextBuilder`) |
| Atomic user+assistant persistence, nothing saved on failed turns | Implemented (`save_exchange`) |
| Bulk delete of all conversations | Implemented in UI only, as a loop of per-conversation deletes on the GUI thread (main_window.py:1361-1377), each audited; not transactional |
| Key-value preferences table | Implemented but unused by behaviour (§5) |
| Long-term / cross-conversation memory, user facts, profile learning | **Absent** (only the static `KAREN_USER_PROFILE` string) |
| Conversation summarisation / rolling summaries | **Absent** (older turns are simply dropped) |
| Semantic / vector memory, embeddings, RAG over chat history | **Absent** — no `embedding`/`vector`/`semantic` identifiers anywhere in `src/karen` |
| Full-text search over messages (FTS5) | **Absent** |
| Token-accurate budgeting | **Absent** (character-based) |
| Persistent document store | **Absent** (documents re-read each time, in-memory only) |
| Desktop action history persistence | **Absent** (in-memory list, actions.py:170, 241-242); only audit rows persist |
| Backup / export / import | **Absent** in code (the `data/karen.db.backup-before-final-sprint` file on disk was produced outside the application code) |
| Retention / auto-purge / VACUUM | **Absent** |
| Encryption at rest | **Absent** (plain SQLite file) |

---

## 10. Data locations

| Mode | Database | Other user data |
|---|---|---|
| Dev | `<cwd>/data/karen.db` (+ `-wal`, `-shm` while open) — normally the project root, or `--home DIR` | `<cwd>/data/recordings` (WAVs deleted after transcription unless `KAREN_KEEP_RECORDINGS=true`), `<cwd>/data/automation_undo` (organize undo JSON), `<cwd>/logs/` |
| Frozen (`KAREN.exe`) | `%LOCALAPPDATA%\KAREN\data\karen.db` (process `chdir`s there, ui/__main__.py:51-52) | `%LOCALAPPDATA%\KAREN\.env`, `logs\`, `data\recordings`, `data\automation_undo` |
| Override | `KAREN_DB_PATH` (absolute or cwd-relative) | |

The doctor opens the DB read-only via URI `?mode=ro` (doctor.py:49) and never migrates.

---

## 11. Privacy properties (from code)

* Conversation text, task titles/notes and reminder text are stored **in plaintext** in SQLite; no encryption, no
  OS-level ACL changes beyond the user profile folder.
* Audit rows intentionally avoid message content (ids, categories, counts) and are secret-scrubbed; they do record
  which **domains** were URL-checked and configuration key names.
* Logs: orchestrator logs ids/counts/kinds only (ai/orchestrator.py:233-236, 296-300).
* Cloud: messages go to Anthropic only with explicit `KAREN_CLOUD_ENABLED=true` + key; `redact_secrets` is applied to
  every message and the system prompt (ai/cloud.py:90-98); every cloud call is audited. Conversation history (up to the
  context window) is sent with each cloud request.
* Deleting a conversation removes its messages via cascade, but SQLite free pages (and the WAL until checkpoint) may
  still contain deleted text — no `secure_delete` pragma, no `VACUUM`.
* Audio: recordings are deleted after transcription by default; wake-word segments are deleted immediately and not
  logged (voice/pipeline.py:249-292).
