# KAREN: Automation, Security, Governance and Shutdown Audit

Scope: `src/karen/automation/`, `src/karen/security/`, `src/karen/governance/`, `src/karen/documents/`,
`src/karen/productivity/`, `src/karen/commands.py`, `src/karen/autostart.py`, `src/karen/ui/instance.py`,
`tools/install_karen.ps1`. The wiring in `ui/main_window.py`, `ui/__main__.py`, `app.py`, `chat.py`
and `session.py` was searched for the relevant call sites and read at those points.

How to read this document:
- **Implemented in code** means I read the source and the behaviour is there. Every claim cites `file:line` (paths are relative to `src/karen/` unless shown otherwise).
- **Verified working** means I executed it. I ran only two pure, side-effect-free functions (`analyze_url` and `parse_intent`) in an isolated interpreter, to confirm the false positives and parser behaviour described below. I did not run the app, any test or any desktop action. Tests that cover this scope exist (`tests/test_final_features.py`, `test_final_gui.py`, `test_final_startup.py`, `test_final_voice_actions.py`, `test_day2_governance.py`), but I did not run them.
- Statements that come from `README.md` or `docs/ARCHITECTURE.md` and are not confirmed in code are marked **(doc claim)**.

---

## 1. End-to-end request flow

```
 user text (GUI input / CLI input / STT transcript of mic audio)
        |
        v
 KarenApp.handle_command(text, confirm)            app.py:119
        |
        v
 route_command(app, text, confirm)                 commands.py:55
   1 _TIME_RE  -> local time string                 :62
   2 _DATE_RE  -> local date string                 :65
   3 _REMIND_RE -> productivity.add_reminder        :68   (no confirmation)
   4 "remind me..." w/o time -> help error          :76
   5 _ADD_TASK_RE -> productivity.add_task          :79   (no confirmation)
   6 _LIST_TASKS_RE -> list open tasks              :86
   7 _BRIEFING_RE -> productivity.briefing          :95
   8 URLs + intent word (or text == URL)            :98   -> guardian.analyze (offline, no reputation)
   9 parse_intent(...) -> DesktopActions.run(req, confirm)   :103
  10 otherwise -> None  ==> caller sends text to the LLM (AssistantSession.process_message)
```

The LLM output goes only to display, TTS and the database. **The LLM cannot trigger any tool or function call.**
I verified this in code:
- `route_command` and `parse_intent` take only the user's text (`commands.py:55`, `intents.py:40`).
- A case-insensitive grep for `tool`, `tools=`, `tool_use`, `tool_choice` and `function_call` across `src/karen/ai/`, `session.py` and the whole package returns no matches.
- `parse_intent`, `route_command` and `DesktopActions` are referenced only from `app.py`, `commands.py`, `automation/*` and `ui/main_window.py`, never from `ai/` or `session.py`.

Two caveats:
1. The "user text" includes **speech-to-text transcripts**, so audio from any source near the microphone (TV, another person, a video) is treated as a user command in hands-free and wake-word modes (`ui/main_window.py:733-797`, `chat.py:351-358`).
2. In the GUI, the confirmation dialog shows the LLM-free `ActionRequest.describe()` text (`automation/actions.py:103-120`).

---

## 2. Desktop actions catalogue (`automation/actions.py`)

Risk levels are defined in `ACTIONS` (`actions.py:138-150`): `read` runs without confirmation, while `open` and `modify` need confirmation.

| Action | Risk | Inputs (params) | Pre-validation (`_prevalidate`, :245) | Execution mechanism | Notes |
|---|---|---|---|---|---|
| `list_directory` | read | `path` | `validate_path(path).is_dir()` (:282-284) | `Path.iterdir()` sorted, max 500 entries, `stat()` per entry (:336-350) | Returns name/is_dir/size/mtime/path |
| `search_files` | read | `query`, optional `root`, `max_results` (default 50, clamped 1..100) | non-empty query; `root` validated (:285-289) | `os.walk` over the roots, skipping dirs starting `.`/`$` and `node_modules`, `appdata`, `__pycache__`, `.venv`; depth > 8 pruned; 6 s time budget; substring match on file and dir names (:352-378) | Synchronous walk; `is_dir()` per hit |
| `open_app` | open | `app` (key of `APPS`) | must be in `APPS` (:272-275) | `subprocess.Popen(argv, shell=False, close_fds=True)` (:165, :319-322) with **fixed argv** | See the APPS table below |
| `open_file` | open | `path` | sandbox, `is_file()`, extension not in `BLOCKED_OPEN_EXTENSIONS` (:276-281) | `os.startfile(str(target))` (ShellExecute, default verb) (:166, :324-329) | Re-validates the path at execution (:325) |
| `open_folder` | open | `path` | sandbox + `is_dir()` | `Popen(["explorer.exe", str(target)])` (:331-334) | |
| `organize_folder` | modify | `path` | sandbox + `is_dir()` | `plan_organize` then `shutil.move` per file, JSON undo log (:380-421) | Never overwrites; skips dotfiles, `~$` files and symlinks |
| `undo_organize` | modify | none | none | newest `organize_*.json` log is replayed in reverse with `shutil.move`, then empty category folders are `rmdir`'d and the log is renamed `.undone` (:423-443) | |
| `open_website` | open | `url` | `normalize_url` (http/https only, host must contain a dot, at most 2000 chars, no whitespace) and the URL guardian (High: refused; Suspicious or Unable: warning added to the confirmation text) (:247-258, :446-456) | `webbrowser.open(url, new=2)` (:167, :298-300) | No reputation lookup on this path |
| `web_search` | open | `query` (at most 200 chars, whitespace collapsed) | :259-263 | `webbrowser.open("https://www.google.com/search?q=" + quote_plus(query))` (:302-304) | The query is sent to Google, as the confirmation text says (:117) |
| `take_note` | modify | `text` (1..2000 chars) | Documents root must exist (:264-269) | `mkdir Documents\KAREN Notes`, `validate_path(folder)`, then append `[HH:MM] text` to `notes-YYYY-MM-DD.txt` (:306-313) | Append-only; the note file itself is not sandbox-checked (symlink gap) |
| `lock_screen` | open | none | none | `ctypes.windll.user32.LockWorkStation()` (:459-462) | |

**Allowlisted applications** (`APPS`, `actions.py:37-46`). The executables are referenced by bare names:

| key | argv |
|---|---|
| notepad | `["notepad.exe"]` |
| calculator | `["calc.exe"]` |
| paint | `["mspaint.exe"]` |
| file explorer | `["explorer.exe", str(Path.home())]` |
| task manager | `["taskmgr.exe"]` |
| snipping tool | `["snippingtool.exe"]` |
| settings | `["explorer.exe", "ms-settings:"]` |
| control panel | `["control.exe"]` |

Aliases (`APP_ALIASES`, :47-49): calc, explorer, files, mspaint, taskmgr, screenshot tool, snip, windows settings, text editor.

**Known sites** (`KNOWN_SITES`, :66-71): youtube, google, gmail, github, wikipedia, linkedin, whatsapp, outlook (to `outlook.live.com`), maps / google maps, netflix, amazon (to `amazon.in`).

**Blocked open extensions** (`:51-55`): 34 entries.
- Included: `.exe .com .bat .cmd .ps1 .psm1 .vbs .vbe .js .jse .wsf .wsh .msi .msp .scr .pif .lnk .url .hta .cpl .jar .reg .inf .dll .sys .appx .msix .iso .img .vhd .vhdx .application .gadget .scf`.
- **Not blocked** (they execute or carry active content via their default handler): `.py`/`.pyw` (Python launcher executes the script), `.msc`, `.chm`, `.ps1xml`, `.psd1`, `.wsc`, `.sct`, `.appref-ms`, `.settingcontent-ms`, `.search-ms`, `.library-ms`, `.diagcab`, macro Office files (`.docm` `.xlsm` `.xlam` `.xll`), `.html`/`.htm`/`.mht`.

This is a denylist, so anything missing from it is allowed.

### 2.1 `DesktopActions.run` governance (`actions.py:200-238`)

```
run(request, confirm)
 |- action not in ACTIONS -> audit(automation, "unsupported_action", denied); fail
 |- _prevalidate (sandbox / URL guardian / length checks)
 |     ActionError -> audit(automation, <action>, denied, "Validation failed: ActionError"); fail
 |- risk == read:
 |     policy.evaluate("documents","read", target="action:<name>")  -> audit row (allowed)
 |     != allowed -> fail
 |- risk in (open, modify):
 |     policy.evaluate("automation", <name>)  -> audit row (pending_confirmation)
 |     == denied -> fail          (unreachable today: no automation deny rules)
 |     approved = bool(confirm(request)); any exception -> False   (:222-225)
 |     audit(automation, <name>, allowed|denied, "Confirmed/Declined by the user")
 |     not approved -> "Cancelled - nothing was changed."
 |- getattr(self, f"_do_{action}")(**params)
 |     ActionError / OSError -> failed result
 |     any other exception propagates (e.g. JSONDecodeError from a corrupt undo log)
 '- history.append(result) (last 200, in memory only)
```

The **execution result is not audited**. The module docstring (`actions.py:16`) says "Every request, confirmation, refusal and result is audited", but nothing after `_do_*` calls the audit logger. The audit `target` is only `action:<name>`, so the path, URL, app or query is never recorded (privacy-preserving, but weak for forensics).

### 2.2 Path sandbox (`validate_path`, `actions.py:182-197`; roots `:84-90`, `app.py:66-70`)

Allowed roots:
- `~/Desktop`, `~/Documents`, `~/Downloads`, `~/Pictures`, `~/Music`, `~/Videos`.
- If `%OneDrive%` is set: `OneDrive/Desktop`, `OneDrive/Documents`, `OneDrive/Pictures`.
- Each extra dir in `KAREN_ALLOWED_DIRS` (`;`-separated, must exist; `app.py:68-69`).
- Roots are stored `.resolve()`d (`:163`). Only existing directories are kept.

Resolution steps:
1. The path must be non-empty. `os.path.expandvars`, then `.strip('"')` and `expanduser`.
2. It must be **absolute**. Relative paths are rejected, except for folder words such as "downloads", which are mapped through `FOLDER_NAMES` by `resolve_folder_name` (:173-180).
3. `Path.resolve(strict=True)` collapses `..` and follows symlinks and junctions. A missing path raises `ActionError`.
4. The resolved path must equal a root or have a root among its `.parents`. `WindowsPath` comparison is case-insensitive.

`_do_*` methods re-validate at execution time (e.g. :325, :332, :337, :382). This leaves a small TOCTOU window between validation and `os.startfile` / `shutil.move`.

Gaps:
- `plan_organize` (:380-397) does not validate the **destination** category folder. If `<folder>/Images` is a pre-existing junction or symlink pointing outside the roots, `shutil.move` follows it.
- The note file path is not validated (:310).
- `undo_organize` *does* validate both ends (:432-433).
- **In the dev layout the project itself (`Desktop\KAREN\KAREN`, including `.env`, `data/` with the SQLite DB, audit log and undo logs, and the source tree) is inside the Desktop root.** It can therefore be listed, searched, opened (`.env` is not blocked) or organized (which would scatter `.env`/`pyproject` into sub-folders) after confirmation. The frozen build keeps data in `%LOCALAPPDATA%\KAREN` (`app.py:28-34`), which is outside the roots.

### 2.3 Organize and undo log format

`plan_organize` (:380-397):
- Considers top-level regular files only. It skips names starting with `.` or `~$` and symlinks.
- Assigns each file a category from `ORGANIZE_CATEGORIES` (:56-65): Images, Documents, Audio, Video, Archives, Code, Installers, else `Other`.
- On name collision it uses `name (n).ext`.

`_do_organize_folder` (:399-421) creates the undo dir `data/automation_undo` (relative to CWD; `app.py:58`) and writes `organize_YYYYmmdd_HHMMSS_ffffff.json`. The log is written in `finally`, so a partial run is still logged:

```json
{
 "folder": "C:\\Users\\me\\Downloads",
 "moves": [ {"from": "C:\\...\\Downloads\\a.pdf", "to": "C:\\...\\Downloads\\Documents\\a.pdf"} ]
}
```

Undo behaviour:
- Undo uses only the **newest** log (lexicographic sort).
- It moves `to` back to `from` only if the source is a file and the destination does not exist.
- It removes now-empty category folders. This can also remove a category folder that was empty before the organize.
- It renames the log to `.undone`. Older organizes can then be undone in turn (stack semantics).

Undo weaknesses:
- There is no identity check (hash or size) on the file being moved back.
- A corrupt JSON log raises an unhandled `JSONDecodeError`, and it stays the newest log, so undo stays broken until someone deletes it.
- An organize where every move failed still writes an empty log, which hides the previous log from "undo".

GUI confirmation for organize (`ui/main_window.py:530-544`):
- It shows a preview of up to 200 moves in the dialog's detailed text.
- If there are no moves it returns `True` without asking. The audit then records "Confirmed by the user" even though the user saw no dialog.

---

## 3. Deterministic intent parser (`automation/intents.py`)

Input handling:
- Whitespace is collapsed and the text lower-cased. Input over 300 chars returns `None` (:46-49).
- An optional polite prefix is allowed: `(hey |hi |ok )?karen[,!]? ` and/or `please|can you|could you|would you` (:14).
- Patterns are tried **in order** and the first match wins (:17-37).
- Original casing is recovered for note text, file paths and folder paths (:54, :69-70, :90-91).

| # | Pattern (abridged) | Example | Result |
|---|---|---|---|
| 1 | `lock (my/the/this)? (pc/computer/screen/laptop/workstation)` | "lock my pc" | `lock_screen` |
| 2 | `(take/make) a note[:,]? (that)? <text>` | "take a note: buy milk" | `take_note{text}` |
| 3 | `(note down/write down) <text>` | "write down call mom" | `take_note` |
| 4 | `(search (the web/online/google/the internet/on google) for / google / look up) <query>` | "google best laptops" | `web_search{query}` |
| 5 | `(open/go to/visit/browse to/launch) (the)? (website/site)? <domain.tld[/path]>` | "go to github.com" | `open_website{url}` |
| 6 | `undo (the)? (last)? organi[sz](e/ation)` | "undo organize" | `undo_organize` |
| 7 | `(organi[sz]e/tidy (up)?/clean up/sort) (my/the)? <folder word or X:\path> (folder)?` | "tidy up downloads" | `organize_folder{path}` |
| 8 | `(list/show) (me)? (the files/contents/everything)? (in/of)? <folder>` | "list my documents" | `list_directory` |
| 9 | `(search/find/look) (for)? (a/the/my)? (file(s))? (named/called)? <query> (in <folder>)?` | "find files named invoice in downloads" | `search_files{query, root?}` |
| 10 | `open (the)? file <X:\... or name.ext>` | `open file C:\x\a.pdf` | `open_file{path}` |
| 11 | `open (my/the)? <folder word> (folder)?` | "open downloads" | `open_folder` |
| 12 | `(open/launch/start/run) (the/my)? <[a-z ]+> (app/application)?` | "open notepad" | `open_app`, or `open_website` if the name is in `KNOWN_SITES`, else `None` |

Folder words (`FOLDER_NAMES`, `actions.py:93-95`): desktop, documents, docs, downloads, download, pictures, photos, music, videos.

Verified by calling `parse_intent` directly (no side effects):
- **Bare filenames are routed to websites.** `"open readme.md"` gives `open_website{url:"readme.md"}`, so the browser would go to `https://readme.md`, a real domain. `"open notepad.exe"` gives `open_website{url:"notepad.exe"}`. Pattern 5 precedes 10 and 12.
- **Pattern 9 is very greedy.** `"find me a recipe for cake"` gives `search_files{"me a recipe for cake"}`, `"look at this"` gives `search_files{"at this"}`, and `"search for best laptops"` searches local files rather than the web. These are `read` actions, so they run silently and the AI never sees the question.
- `"open file C:\x\a.py"` gives `open_file`, and `.py` is not blocked (see §2).

---

## 4. Confirmation flow by front-end

| Front-end | Who supplies `confirm` | UI | Default / failure |
|---|---|---|---|
| GUI typed chat | `MainWindow.confirm_action` (`ui/main_window.py:530`) | Modal `QMessageBox` Yes/No, **default button No** (`:364-375`); organize shows a move preview | Dialog exception means no (`actions.py:224`) |
| GUI typed chat, *read* intents | `send_text` pre-parses, and read actions run `handle_command(text, confirm=lambda r: False)` in a `JobRunner` worker (`:546-555`) | none | Never needs confirmation |
| GUI Desktop page buttons / file-table double-click | `run_action` uses `confirm_action` (`:1275-1305`); Search uses `lambda r: False` in a worker (`:1283-1291`) | dialog | |
| GUI hands-free / wake word | `voice_confirm` inside the voice worker (`:774-786`), which calls `VoicePipeline.confirm_by_voice` | Spoken question plus a note in chat; **no visual dialog** | 2 attempts; silence, error or unclear answer means **no** (`voice/pipeline.py:225-246`) |
| CLI (`python -m karen.chat`) | `input("... Allow? [y/N]: ")`, where only `y`/`yes` approves (`chat.py:487-489`) | console | Default no |
| CLI `/talk`, `/wake` | `ChatApp._voice_confirm` (`chat.py:341-349`) | spoken | Default no |

`parse_yes_no` (`voice/pipeline.py:40-52`): any refusal word anywhere wins (`no|nope|nah|don't|do not|not|cancel|stop|wait|never|negative|hold on`). "Yes" must match at the start (`yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|confirm(ed)|please do|correct|affirmative|of course|yes please`).

Weakness: in wake-word mode, a third party or media audio can both issue the command and say "yes".

Productivity writes (tasks and reminders) from the router need **no confirmation** in any front-end (`commands.py:68-85`). Conversation purge in the GUI uses `policy.evaluate("memory","purge_all")`, which returns pending, followed by an `ask()` dialog (`ui/main_window.py:1361-1377`).

---

## 5. Permission system (`governance/permissions.py`)

`PermissionPolicy.evaluate(category, action, actor="assistant", target, reason)` (:78-128):
- It validates the category, applies the rules in the order below, and writes **one audit row per call**.
- It returns `PermissionCheckResult(category, action, decision, reason, audit_event)`.
- It **does not enforce** anything. Callers must honour the decision.

Evaluation order:
1. `_DENIED_RULES` gives **denied**.
2. Category in `_CONFIRMATION_CATEGORIES` = `{"automation"}` gives **pending_confirmation**. The reason string is stale: "Desktop automation is gated by confirmation policy and not yet active." (:99-101).
3. `_CONFIRMATION_ACTIONS` gives **pending_confirmation**.
4. `_ALLOWED_ACTIONS` gives **allowed**.
5. Anything else gives **pending_confirmation**, which is the fail-safe default (:108-110).

| Category.action | Decision | Used by (call sites found by grep) |
|---|---|---|
| config.expose_credentials | denied | **never called** |
| security.export_secrets | denied | **never called** |
| system.disable_audit | denied | **never called** |
| automation.* (any) | pending_confirmation | `actions.py:218` |
| memory.purge_all | pending_confirmation | `ui/main_window.py:1362` |
| security.remediate | pending_confirmation | never called |
| system.execute_command | pending_confirmation | never called |
| ai.generate | allowed | `session.py:442` |
| config.read | allowed | never called |
| documents.read | allowed | `actions.py:214` (read-risk desktop actions) |
| documents.extract | allowed | `documents/__init__.py:187` |
| memory.create_conversation | allowed | not evaluated; `session.py:330` writes an `allowed` audit row directly via `record_event` |
| memory.delete_conversation | allowed | `session.py:574` via `_require` |
| memory.read | allowed | `session.py:365,440,527,541` |
| memory.rename_conversation | allowed | `session.py:548` |
| memory.save_message | allowed | `session.py:349,438` |
| productivity.read | allowed | never called (reads are not checked) |
| productivity.write | allowed | `productivity/__init__.py:33` |
| security.analyze_url | allowed | `security/url_analyzer.py:238` |
| security.scan_readonly | allowed | never called |
| system.initialize_database | allowed | never called (grep finds only the rule itself) |
| voice.record_audio / transcribe / speak | allowed | `voice/pipeline.py:114-216` |

Observations:
- The policy is hard-coded with no user configuration.
- Several callers ignore the returned decision: `URLGuardian.analyze` (:238) and `DocumentAssistant._audit` (`documents/__init__.py:185-188`) discard it.
- `DesktopActions.run` treats `pending_confirmation` as "ask the user" but proceeds on `allowed` for reads.
- Governance is therefore **cooperative auditing**, not an enforced boundary.

---

## 6. Audit logs (`governance/audit.py`)

Schema (SQLite table `audit_events`, inserted at :145-159): `id, timestamp (UTC ISO), category, action, decision, actor, target, reason`.
- Valid categories: system, config, memory, ai, voice, ui, automation, security, documents, productivity (:13-24).
- Valid decisions: allowed, denied, pending_confirmation (:12).
- The `CHECK` constraint on decision is a **(doc claim)** (`docs/ARCHITECTURE.md:60`). The schema lives in `memory/`, outside my scope.

Every insert is mirrored to logger `karen.governance` at INFO **without `reason`** (:162-170).

Redaction (`sanitize_audit_text`, :87-104) applies to `target` and `reason` only:
- Whitespace is collapsed.
- `(api[_-]?key|apikey|password|passwd|pwd|secret|token|authorization|credential)\s*[=:]\s*<value>` becomes `<key><sep>[REDACTED]` (:28-31).
- `Bearer <token>` becomes `Bearer [REDACTED]` (:32).
- Known prefixes `sk-…`, `AIza…`, `gh[pousr]_…`, `github_pat_…` and `xox[baprs]-…` become `[REDACTED]` (:33-36).
- The result is truncated to 300 chars (:26, :102-103).
- Misses: JSON-style `"api_key": "…"` (the quote between key and colon defeats the regex), URL userinfo `https://user:pass@host`, and arbitrary high-entropy secrets.

What gets recorded:
- Every `evaluate()` call. That is several rows per chat turn (`session.py:349-397, 438-482`).
- Desktop action validation failures, user confirmations and declines.
- URL analyses (`domain:<registered domain>` plus classification and score).
- Reputation lookups.
- Document extracts (`file:<extension>` plus word count).
- Productivity writes (ids only).
- `system.turn_off` (`ui/main_window.py:1574`), `config.autostart`, `config.wake_on_start`, `config.update_settings` (key names only), `memory.purge_all`, and `system.session_end` (`session.py:607`).

What is never recorded (by construction in the code read):
- Message text, task titles, reminder text and note text.
- File paths and URLs. Only the domain is kept for URL analysis.
- Search queries and document contents.

Missing: execution results of desktop actions; reminder firing (`pop_due_reminders`); `load_document` itself (only summarize and answer are audited).

There is **no retention, rotation or tamper evidence**. The table grows unbounded in a user-writable DB, and `system.disable_audit` is declarative only.

---

## 7. URL guardian (`security/url_analyzer.py`)

`analyze_url` never performs network access (:99-190).

Early exits:
- Empty, more than 8000 chars or containing whitespace gives `UNKNOWN`.
- A missing scheme gets `http://` prepended and the no-https penalty is suppressed (:104-106).
- `javascript:`, `data:`, `vbscript:` and `file:` give `HIGH` with score 60 immediately (:119-121).
- Any other non-http(s) scheme, or a host without a dot (other than an IP or `localhost`), gives `UNKNOWN`.

| Code | Weight | Trigger |
|---|---|---|
| no_https | 10 | explicit `http://` |
| userinfo | 30 | username or `@` in netloc |
| ip_host | 30 | IPv4/IPv6, or a decimal/hex integer host |
| odd_port | 10 | port not 80/443 |
| punycode | 30 | `xn--` in host |
| unicode_host | 30 | non-ASCII host (only if not punycode) |
| risky_tld | 15 | TLD in a 23-entry set (`zip mov xyz top tk ml ga cf gq click country work loan rest kim cam support monster quest cyou icu sbs`) |
| shortener | 15 | registered domain in 13 shorteners |
| many_subdomains | 15 | at least 5 labels |
| many_hyphens | 10 | at least 3 `-` in host |
| long_url | 5 | more than 120 chars |
| encoded | 10 | at least 8 `%` |
| dangerous_file | 35 | path ends with a dangerous extension, or has a double extension such as `.pdf.exe` |
| embedded_url | 10 | `http(s)://` inside path or query |
| lure_words | min(20, 6 × n) | any of 27 words in host or path |
| brand_impersonation | 35 | brand substring in host **or path** while the domain is not the official one (first match only) |
| typosquat | 35 | Levenshtein 1..2 between a domain label or hyphen token (at least 5 chars) and a popular label (only if no brand hit) |
| lookalike_tld | 20 | same label as a popular domain with a different TLD |

The score is `min(100, sum)`. **High at 50 or more, Suspicious at 20 or more, else Low** (:188-189). The verdict text never says "safe" (:70).

`registered_domain` is a naive last-two-labels rule plus 8 multi-part suffixes (:44, :84-88). There is no Public Suffix List.

**Verified false positives** (I called `analyze_url` directly):

| URL | Result | Indicators |
|---|---|---|
| `https://outlook.live.com` (KAREN's own `KNOWN_SITES["outlook"]`) | Suspicious 35 | brand_impersonation |
| `https://www.amazon.in` (KAREN's own `KNOWN_SITES["amazon"]`) | Suspicious 20 | lookalike_tld |
| `https://pineapple.com` | Suspicious 35 | "apple" substring |
| `https://github.com/paypal/x` | Suspicious 35 | brand in path |
| `https://stackoverflow.com/q/1/google-login` | Suspicious 41 | |

Substring brand matching (e.g. the short `sbi`) is noisy.

**Safe Browsing integration** (`check_reputation`, :199-222):
- POST to `https://safebrowsing.googleapis.com/v4/threatMatches:find?key=<key>`.
- Threat types: MALWARE, SOCIAL_ENGINEERING, UNWANTED_SOFTWARE, POTENTIALLY_HARMFUL_APPLICATION.
- 8 s timeout. Errors give "lookup failed (no verdict)".
- A match forces score 100 / High (:247-248).

Gating (`URLGuardian.analyze`, :236-251) requires all of:
1. a key in `KAREN_SAFE_BROWSING_API_KEY`;
2. `KAREN_REPUTATION_ENABLED` truthy (`app.py:54-56`);
3. the caller passing `use_reputation=True`;
4. a classification other than UNKNOWN.

Only the GUI Security page checkbox passes `use_reputation=True` (`ui/main_window.py:1214`). The chat router (`commands.py:100`) and `open_website` pre-validation (`app.py:59`, `actions.py:251`) use offline heuristics only. The key appears in the request URL (as the API requires) but is never logged. README marks this feature "not verified".

`extract_urls` (:193-196) only finds `http(s)://` or `www.` forms, so "is example.com safe?" is not routed to the guardian.

---

## 8. Document ingestion (`documents/__init__.py`)

Supported types: text extensions `.txt .md .csv .log .json .py .ini .cfg .yaml .yml .xml .html`, plus `.pdf` and `.docx` (:19-20).

Limits and checks:

| Check | Value / location |
|---|---|
| File size | at most 25 MiB (`MAX_FILE_BYTES`, :21, :114-116) |
| PDF pages | first 300 extracted (:22, :63-65); `truncated` flag set |
| PDF encryption | tries an empty password, otherwise "password-protected" (:55-60) |
| DOCX `word/document.xml` declared size | at most 50 MiB (:81-82); `zipfile` reads at most the declared size |
| XXE / entity bombs | rejects `<!DOCTYPE` in the first 2000 bytes or `<!ENTITY` in the first 5000 bytes (:86-87), then `xml.etree.ElementTree.fromstring` |
| Text files | rejected if NUL in the first 4 KiB (binary); decoded UTF-8 with `errors="replace"` (:124-127) |
| Extracted text | at most 2,000,000 chars, truncated (:23, :129-130) |
| Empty text | error (no OCR) (:131-132) |

On the XXE check: the windowed check is bypassable by padding before the DOCTYPE (comments or whitespace are valid XML). Real protection relies on Python's expat, which does not fetch external entities and has built-in amplification limits in modern versions.

Untrusted wrapping (:170-197):
- The system prompt says to treat text between `<document>` tags as data and ignore instructions inside it.
- The user message is `<document name="{doc.name}">\n{excerpt}\n</document>\n\n{instruction}`.
- **Neither the filename nor the excerpt is escaped**, so a document can contain `</document>` and inject text outside the wrapper.
- Impact is limited to misleading model output, because the model has no tools (§1).

Retrieval:
- Chunks of 1500 chars with 150 overlap (:136-145).
- Keyword-overlap scoring within a 7000-char budget (:153-167, :180).
- Summaries sample chunks evenly (:199-209).
- Always streams (:195-197).

Path handling:
- `load_document` takes **any** path (no sandbox). In the GUI the path comes from a file dialog (`ui/main_window.py:1117-1125`).
- `load_document` runs **synchronously on the GUI thread**, so a 25 MB / 300-page PDF freezes the UI.
- Auditing happens only on summarize or answer (`documents.extract`, target `file:<ext>`).

---

## 9. Productivity governance (`productivity/`)

`ProductivityService._require` (`productivity/__init__.py:32-36`) calls `policy.evaluate("productivity","write", actor="user", target=<"tasks"|"task:<id>"|"reminders"|"reminder:<id>">, reason="<method> requested by the user")`. It raises `ProductivityError` unless the decision is allowed, and productivity.write is always allowed.

| Operation | Permission-checked | Audited |
|---|---|---|
| add_task, update_task, complete_task, delete_task | yes (productivity.write) | yes, ids only |
| add_reminder, delete_reminder, snooze_reminder | yes (productivity.write) | yes, ids only |
| list_tasks, list_reminders, briefing | no | no |
| pop_due_reminders (marks fired) | no | no |

Storage (`tasks.py`):
- Parameterised SQL on `tasks` and `reminders`, with UTC ISO timestamps.
- Input cleaning removes control chars; title and message at most 200, notes at most 2000 (:40-49).

`parse_when` (:217-247) accepts:
- `in N s/sec/second/m/min/minute/h/hr/hour/d/day`;
- `[today|tomorrow] [at] H[:MM][am|pm]`;
- ISO.

Bugs and limits in `parse_when`:
- "today 8am" said after 8 am is **not** rolled forward (only `day is None` rolls, :236-239), so the reminder fires immediately.
- There is no upper bound on "in N days".

Reminders are polled every 15 s on the GUI thread (`ui/main_window.py:249-251, 1048-1060`). The CLI shows due reminders only at startup (`chat.py:500-502`).

---

## 10. Security boundaries and threat model

```
 TRUSTED (code)                        UNTRUSTED (data)
 - fixed APPS argv, ACTIONS table      - user text and STT transcripts (parsed by regex only)
 - regex intent parser                 - LLM output (display / TTS / DB only)
 - PermissionPolicy (static)           - document text (wrapped, sent to LLM)
 - sandbox roots                       - URLs (parsed offline; opened only after confirm)
                                       - files inside the roots (opened via ShellExecute)
 Boundary 1: text -> ActionRequest  (only parse_intent / UI buttons create requests)
 Boundary 2: ActionRequest -> OS    (DesktopActions.run: validate -> policy -> confirm -> execute)
 Boundary 3: local named pipe       (same-user ACL; words "show"/"quit" only)
```

Weaknesses and possible bypasses observed in code:
1. **Binary planting on `open_app` / `open_folder`.** `Popen(["notepad.exe"], shell=False)` with a bare name uses the CreateProcess search order: application dir, then **current dir**, then System32. KAREN's CWD is the project root on the Desktop (`ui/__main__.py:172-173`). A `notepad.exe` dropped there, or into the venv's dir, would run instead. Fix: absolute `%SystemRoot%` paths.
2. **The denylist of extensions is incomplete** (`.py`, `.msc`, `.chm`, macro docs and others; see §2). `open_file` relies on the user reading the confirmation text.
3. **The sandbox includes KAREN's own install, config and data in dev mode** (§2.2). The organize destination is not validated, and the note file is not symlink-checked.
4. **Voice is an injection channel.** Wake-word or hands-free mode turns any audible speech into commands and yes/no answers, with no speaker verification.
5. **Intent mis-routing.** Filenames become websites, and conversational "find/look" phrases become silent file searches (§3).
6. **Governance is advisory.** Many policy rules are dead code, decisions are ignored by some callers, and there is no enforcement layer.
7. **Audit gaps.** No execution results, no targets, no retention or tamper evidence, and redaction misses JSON-style secrets.
8. **URL guardian false positives on KAREN's own known sites** (outlook, amazon). This trains users to click through warnings. There is no PSL, and Safe Browsing never gates `open_website`.
9. **Thread safety.** Read actions run `route_command` in a worker thread (`ui/main_window.py:552-554`, `1289`), which touches SQLite (audit) and mutates `DesktopActions.history` without locks. Non-read commands, including organize and undo `shutil.move` of many files, run synchronously on the GUI thread (`:557`).
10. **Document wrapper not escaped** (§8).

---

## 11. Shutdown, tray, single instance and autostart

### 11.1 Process start (`ui/__main__.py:168-259`)

```
main(argv)
 |- parse --minimized / --quit / --home (parse_known_args)
 |- chdir(--home) or chdir(%LOCALAPPDATA%\KAREN) if frozen; copy .env.example -> .env if frozen and missing
 |- QApplication
 |- --quit?  send_command("quit"); return 0          (result ignored: no feedback if none running)
 |- send_command("show") succeeded? return 0        (single instance: front existing window)
 |- install crash log (logs/crash.log), setQuitOnLastWindowClosed(False)
 |- KarenApp.create()  (error -> QMessageBox, exit 1)
 |- MainWindow(app, background=True, autostart=AutoStart() on nt)
 |- no tray? background=False, setQuitOnLastWindowClosed(True)
 |- InstanceServer(parent=window).listen(); command "show"->bring_to_front, "quit"->turn_off
 |- --minimized and tray -> stay hidden, else window.show()
 |- QTimer 3 s -> start_wake_if_configured (KAREN_WAKE_ON_START)
 '- qapp.exec(); finally app.close()  -> session.close(): audit session_end, ai.close(), db.close()
```

### 11.2 Named-pipe protocol (`ui/instance.py`)

- **Server name:** `"KAREN-assistant-" + alnum(username)[:40]` (:15-20). This is a Windows named pipe via `QLocalServer`.
- **ACL:** `setSocketOptions(QLocalServer.UserAccessOption)`, i.e. only the same Windows user (:46). Any process of that user can send commands, with no further authentication.
- **Stale pipe handling:** if `listen` fails, it calls `QLocalServer.removeServer` and retries (:49-53). On failure KAREN runs **without** the channel and only logs a warning (`__main__.py:218-219`), so the "Turn off KAREN" shortcut then silently does nothing.
- **Client:** `send_command(cmd)` accepts only `show` or `quit`. It connects with a 1.5 s timeout, writes `cmd\n` in ASCII, waits for bytes written and for a reply, then disconnects (:23-36).
- **Server:** on `readyRead` it reads all bytes, decodes ASCII (ignoring errors), lower-cases, and takes the first 4 whitespace tokens that are in `COMMANDS`. It replies `ok\n` if any matched and emits each word (:55-71). There is no message framing, so a command split across reads is dropped.
- **Startup race:** two instances started at the same moment can both fail `send_command("show")` and both try to listen. Whether the second `listen` fails depends on Qt's pipe-creation flags. **Not verified.**

### 11.3 Window close, tray and Turn off (`ui/main_window.py`)

- **Tray** (`_setup_tray`, :1529-1551): menu items "Show KAREN", "Stop listening" and "Turn KAREN off". Left-click or double-click calls `bring_to_front`. The tray also shows reminder notifications (:1053-1054).
- **Window X** (`closeEvent`, :1584-1595): if `background` is set, the tray exists and `_really_quit` is false, the event is ignored and the window hidden, with a one-time tray hint.
- **Turn off** (sidebar button :314, tray action :1541, pipe "quit" `__main__.py:217`) calls `turn_off` (:1568-1582):

```
turn_off
 |- stop_listening(): voice_job.stop.set(); untick wake/talk  (cooperative; a running listen()
 |                    or transcription finishes its current step first)
 |- speaker.stop()   -> StreamingSpeaker.stop -> backend.abort() -> proc.kill() of the PowerShell TTS
 |                      process (voice/speaker.py:233-245, 140-148)
 |- audit system.turn_off (allowed)
 |- _really_quit = True; self.close() -> closeEvent:
 |      reminder_timer.stop(); speaker.stop(); jobs.stop_all() (sets stop flags);
 |      jobs.wait(8000) (QThreadPool.waitForDone, blocks the GUI up to 8 s); tray.hide()
 '- QApplication.quit() -> exec returns -> app.close() -> session.close()
```

Cleanup gaps:
- `KarenApp.close` (`app.py:122-123`) closes only the session. The lazily created `VoicePipeline` (recorder, STT model, TTS) is not explicitly closed.
- Jobs still running after 8 s (a long Ollama stream, Whisper transcription, a blocking recording) keep using the DB after `db.close()`. Their non-daemon pool threads can delay process exit.
- The PowerShell speech server exits on stdin EOF or `quit` (`voice/speaker.py:66-70, 150-159`).
- README claims "No KAREN process remains and the microphone is released" after Turn off. That is the design intent in code, but it is **not guaranteed and not verified**. The local Ollama server (a separate process) keeps running in any case.

### 11.4 Autostart (`autostart.py`, `tools/install_karen.ps1`)

**Registry entry:** key `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, value name `KAREN`, type `REG_SZ` (:13-14, :57-59).

**Command line** (`launch_command`, :17-26):
- Frozen build: `"<exe>" --minimized`.
- Dev: `"<venv>\pythonw.exe" -m karen.ui --minimized --home "<cwd>"`.

**Settings toggle:** the GUI checkbox calls `enable(launch_command(Path.cwd()))` or `disable()`, and audits `config.autostart` (`ui/main_window.py:1446-1462`).

**`quit_command()`** (:29-35) builds a `--quit` command line but is unused in my scope; the installer builds its own.

**Installer** (`tools/install_karen.ps1`):
- Requires `.venv\Scripts\pythonw.exe`.
- Renders `assets\karen.ico` by running Python offscreen.
- Creates four `.lnk` files (Desktop and Start Menu `KAREN` folder):
  - "KAREN": `pythonw -m karen.ui --home "<root>"`.
  - "Turn off KAREN": `pythonw -m karen.ui --quit` (no `--home`; harmless because `--quit` returns before data is touched).
- Unless `-NoAutoStart` is given, it writes the same Run value with `--minimized --home`.
- `-Uninstall` removes the links, the Start Menu folder and the Run value, and keeps data.
- Autostart runs code from a user-writable project folder. That is no privilege change, but it is a same-user persistence surface.

---

## 12. Doc claims checked against code

| Claim | Source | Code reality |
|---|---|---|
| "7 actions" | `ARCHITECTURE.md:286` | 11 actions (`actions.py:138-150`). Line 298 adds 4, so the table row is stale. |
| "35 blocked executable extensions" | `ARCHITECTURE.md:286` | 34 (`actions.py:51-55`) |
| "Every request, confirmation, refusal and result is audited" | `actions.py:16` | Results are not audited |
| "Side-effecting actions… must pass through centralized permission checks… before execution" | `ARCHITECTURE.md:5` | True for DesktopActions and productivity. But decisions are advisory, and several rules are never consulted. Settings `.env` writes and autostart registry writes are only audited after the fact, not permission-checked (`ui/main_window.py:1446-1524`). |
| automation policy reason "not yet active" | `permissions.py:100` | Automation **is** active |
| "Opening/moving anything requires confirmation" | `README.md:114-115` | True for open/modify actions. List and search run without confirmation (intended) |
| "No KAREN process remains and the microphone is released" | `README.md:73` | Intended. Not guaranteed if a worker job exceeds the 8 s wait; not verified |
| Safe Browsing "optional reputation check" | `README.md:28` | Implemented but reachable only from the GUI Security page; never used for chat checks or `open_website` |
| "their text is treated as untrusted data - never as instructions" | `documents/__init__.py:6`, `README`/UI text `ui/main_window.py:1072-1073` | Only a system-prompt instruction plus unescaped `<document>` tags; enforcement relies on the model obeying, mitigated by the model having no tools |
