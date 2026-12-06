"""MANUAL live check of every KAREN capability on the real PC.

    .\\.venv\\Scripts\\python.exe tests\\manual_all_actions_check.py

Real effects (all reversible / cleaned up): approved apps are opened and the
windows this script opened are closed again; Explorer windows it opened are
closed; one browser tab for YouTube and one Google search tab are opened (left
open); a note line is appended to Documents\\KAREN Notes; a temporary test folder
in Documents is organised, undone and deleted; KAREN speaks one short sentence.
NOT executed automatically: "lock my pc" (would lock your screen).
Tasks/reminders/chat use a temporary database (your data is not changed).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from karen.app import KarenApp  # noqa: E402
from karen.automation import ActionRequest  # noqa: E402
from karen.config import load_config  # noqa: E402
from karen.memory import DatabaseManager  # noqa: E402

RESULTS: list[tuple[str, str, str]] = []


def record(area: str, name: str, ok: bool | None, detail: str = "") -> None:
    status = "PASS" if ok else ("SKIP" if ok is None else "FAIL")
    RESULTS.append((area, name, status))
    print(f"  [{status}] {name}" + (f"  - {detail}" if detail else ""))


def ps(script: str) -> str:
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, text=True, timeout=60)
    return out.stdout.strip()


def explorer_windows() -> list[str]:
    raw = ps("(New-Object -ComObject Shell.Application).Windows() | ForEach-Object { $_.HWND }")
    return [x for x in raw.split() if x.strip()]


def close_explorer_windows(hwnds: list[str]) -> None:
    if not hwnds:
        return
    ids = ",".join(hwnds)
    ps(f"$keep=@({ids}); (New-Object -ComObject Shell.Application).Windows() | "
       "Where-Object { $keep -contains $_.HWND } | ForEach-Object { $_.Quit() }")


def new_processes(names: list[str], since: datetime) -> list[int]:
    stamp = since.strftime("%Y-%m-%dT%H:%M:%S")
    raw = ps(f"Get-Process -Name {','.join(names)} -ErrorAction SilentlyContinue | "
             f"Where-Object {{ $_.StartTime -ge [datetime]'{stamp}' }} | ForEach-Object {{ $_.Id }}")
    return [int(x) for x in raw.split() if x.strip().isdigit()]


def stop(pids: list[int]) -> bool:
    if not pids:
        return True
    ps("Stop-Process -Id " + ",".join(map(str, pids)) + " -ErrorAction SilentlyContinue")
    time.sleep(1)
    return not any(ps(f"Get-Process -Id {p} -ErrorAction SilentlyContinue | ForEach-Object Id") for p in pids)


APP_PROCESSES = {
    "notepad": ["Notepad"], "calculator": ["CalculatorApp", "Calculator"], "paint": ["mspaint", "Paint"],
    "task manager": ["Taskmgr"], "snipping tool": ["SnippingTool", "ScreenClippingHost"],
    "settings": ["SystemSettings"],
}


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    config = load_config(env_file=ROOT / ".env")
    app = KarenApp(config, db=DatabaseManager(tmp / "check.db"))
    yes = lambda r: True  # noqa: E731 - the user asked for every action to be executed
    print(f"KAREN live action check - {datetime.now():%Y-%m-%d %H:%M}\nAI: {app.ai_status()[1]}\n")

    # ------------------------------------------------------------- apps
    print("Desktop applications (opened, verified, then closed):")
    # Settings is a UWP app: its window belongs to ApplicationFrameHost and its process is often already
    # running in the background, so check for a visible window titled "Settings" instead of a new process.
    ps("Get-Process SystemSettings -ErrorAction SilentlyContinue | Stop-Process -ErrorAction SilentlyContinue")
    time.sleep(1)
    res = app.handle_command("open settings", yes)
    time.sleep(6)
    title = ps("Get-Process | Where-Object { $_.MainWindowTitle -eq 'Settings' } | ForEach-Object { $_.ProcessName }")
    ps("Get-Process SystemSettings -ErrorAction SilentlyContinue | Stop-Process -ErrorAction SilentlyContinue")
    record("apps", "open settings", bool(res and "Opened" in res.text and title), f"window host: {title or 'none'}; closed")
    for key in ("notepad", "calculator", "paint", "snipping tool", "task manager"):
        t0 = datetime.now()
        res = app.handle_command(f"open {key}", yes)
        time.sleep(4)
        pids = new_processes(APP_PROCESSES[key], t0)
        closed = stop(pids)
        note = f"{len(pids)} new process(es)" + ("" if closed else "; could not close (elevated) - close it yourself")
        record("apps", f"open {key}", bool(res and "Opened" in res.text and pids), note)
    for key in ("file explorer", "control panel"):
        before = explorer_windows()
        res = app.handle_command(f"open {key}", yes)
        time.sleep(4)
        new = [h for h in explorer_windows() if h not in before]
        close_explorer_windows(new)
        record("apps", f"open {key}", bool(res and "Opened" in res.text), f"{len(new)} Explorer window(s) opened & closed")

    # ------------------------------------------------------------- folders & files
    print("\nFolders & files:")
    for folder in ("documents", "downloads", "desktop"):
        res = app.handle_command(f"list my {folder}", yes)
        record("files", f"list my {folder}", bool(res and res.data and res.data.success),
               res.data.message if res and res.data else "")
    res = app.handle_command("find files named KAREN", yes)
    record("files", "find files named KAREN", bool(res and res.data and res.data.success), res.data.message)
    before = explorer_windows()
    res = app.handle_command("open downloads", yes)
    time.sleep(4)
    new = [h for h in explorer_windows() if h not in before]
    close_explorer_windows(new)
    record("files", "open downloads (folder)", bool(res and res.data.success and new), "window opened & closed")

    docs = next(r for r in app.actions.roots if r.name.lower() == "documents")
    test_dir = docs / f"KAREN Action Test {datetime.now():%H%M%S}"
    test_dir.mkdir()
    for n in ("photo.jpg", "report.pdf", "song.mp3", "archive.zip", "script.py", "readme.txt"):
        (test_dir / n).write_text("KAREN test file", encoding="utf-8")
    t0 = datetime.now()
    res = app.actions.run(ActionRequest("open_file", {"path": str(test_dir / "readme.txt")}), yes)
    time.sleep(4)
    stop(new_processes(["Notepad"], t0))
    record("files", "open file (readme.txt)", res.success, res.message)
    (test_dir / "fake.exe").write_text("x")
    res = app.actions.run(ActionRequest("open_file", {"path": str(test_dir / "fake.exe")}), yes)
    record("files", "opening an .exe is BLOCKED", not res.success and "blocked" in res.message, res.message)
    (test_dir / "fake.exe").unlink()
    res = app.handle_command(f"organize {test_dir}", yes)
    layout = sorted(p.relative_to(test_dir).as_posix() for p in test_dir.rglob("*") if p.is_file())
    record("files", "organize test folder", bool(res and res.data.success and "Images/photo.jpg" in layout),
           ", ".join(layout))
    res = app.handle_command("undo organize", yes)
    layout = sorted(p.relative_to(test_dir).as_posix() for p in test_dir.rglob("*") if p.is_file())
    record("files", "undo organize", bool(res and res.data.success and "photo.jpg" in layout), ", ".join(layout))
    shutil.rmtree(test_dir)
    record("files", "test folder removed", not test_dir.exists())

    # ------------------------------------------------------------- web, notes, lock
    print("\nWeb, notes, lock:")
    res = app.handle_command("open youtube", yes)
    record("web", "open youtube (browser tab)", bool(res and res.data.success), res.text.splitlines()[0])
    res = app.handle_command("go to http://paypal-login-verify.secure-account.xyz/update", yes)
    record("web", "phishing website REFUSED", bool(res and not res.data.success and "won't open" in res.text),
           res.text.splitlines()[0][:90])
    res = app.handle_command("google KAREN personal assistant test", yes)
    record("web", "web search (browser tab)", bool(res and res.data.success), res.text.splitlines()[0])
    res = app.handle_command(f"take a note: KAREN action check at {datetime.now():%H:%M}", yes)
    note_file = docs / "KAREN Notes" / f"notes-{datetime.now():%Y-%m-%d}.txt"
    record("notes", "take a note", bool(res and res.data.success and note_file.is_file()
                                         and "KAREN action check" in note_file.read_text(encoding="utf-8")),
           str(note_file))
    res = app.handle_command("lock my pc", lambda r: False)
    record("system", "lock my pc - asked, answered NO, not locked", bool(res and "Cancelled" in res.text))
    record("system", "lock my pc - actually locking", None, "not run automatically; say/type it yourself")

    # ------------------------------------------------------------- safety refusals
    print("\nSafety refusals:")
    for label, req in (("C:\\Windows is outside the sandbox", ActionRequest("list_directory", {"path": "C:\\Windows"})),
                       ("cmd is not an approved app", ActionRequest("open_app", {"app": "cmd"})),
                       ("unknown action refused", ActionRequest("delete_everything", {}))):
        res = app.actions.run(req, yes)
        record("safety", label, not res.success, res.message[:80])
    declined = app.actions.run(ActionRequest("open_app", {"app": "notepad"}), lambda r: False)
    record("safety", "declined permission -> nothing opens", not declined.success, declined.message)

    # ------------------------------------------------------------- productivity
    print("\nTasks, reminders, briefing, time:")
    res = app.handle_command("add task: check every KAREN action", yes)
    record("productivity", "add task", bool(res and res.kind == "task"), res.text)
    res = app.handle_command("what are my tasks?", yes)
    record("productivity", "list tasks", bool(res and "check every KAREN action" in res.text))
    tid = app.productivity.list_tasks()[0].id
    app.productivity.complete_task(tid)
    record("productivity", "complete task", app.productivity.tasks.get(tid).status == "done")
    res = app.handle_command("remind me to stretch in 5 seconds", yes)
    time.sleep(6)
    due = app.productivity.pop_due_reminders()
    record("productivity", "reminder fires on time", [r.message for r in due] == ["stretch"], res.text)
    res = app.handle_command("daily briefing", yes)
    record("productivity", "daily briefing", bool(res and "briefing" in res.text), res.text[:80])
    record("info", "what time is it", app.handle_command("what time is it?", yes).text.startswith("It's"))
    record("info", "what's the date", app.handle_command("what's the date today", yes).text.startswith("Today is"))

    # ------------------------------------------------------------- security
    print("\nSecurity guardian:")
    for url, expect in (("https://www.google.com", "Low"), ("https://paypa1.com/signin", "Suspicious"),
                        ("http://192.168.4.20:8080/login.php", "High")):
        res = app.handle_command(f"is {url} safe?", yes)
        record("security", f"{url} -> {expect}", bool(res and res.text.startswith(expect)), res.text.splitlines()[0])

    # ------------------------------------------------------------- AI, documents, voice
    print("\nAI, documents, voice (real local model, real speech engines):")
    t = time.monotonic()
    ctx = app.session.process_message("In one short sentence, what can you help me with?")
    record("ai", "chat reply from local AI", len(ctx.ai_response) > 10,
           f"{time.monotonic() - t:.1f}s: {ctx.ai_response[:90]!r}")
    ctx2 = app.session.process_message("What did I just ask you?", conversation_id=ctx.conversation_id)
    record("ai", "remembers the conversation", "help" in ctx2.ai_response.lower() or "ask" in ctx2.ai_response.lower(),
           ctx2.ai_response[:90])
    docx = tmp / "notes.docx"
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {w}><w:body><w:p><w:r><w:t>'
                   "The forensics project is due on 20 January and needs a 10 page report.</w:t></w:r></w:p>"
                   "</w:body></w:document>")
    from karen.documents import load_document
    answer = app.documents.answer(load_document(docx), "When is the project due?")
    record("documents", "document question answered", "20" in answer and "jan" in answer.lower(), answer[:90])
    pipeline = app.voice()
    if pipeline is None:
        record("voice", "voice pipeline", False, app.voice_error or "")
    else:
        wav = pipeline.tts.synthesize_to_wav("Hey Karen, remind me to call mom at five.", tmp / "say.wav")
        heard = pipeline.stt.transcribe(wav)
        record("voice", f"speech-to-text ({getattr(pipeline.stt, 'model_name', pipeline.stt.name)})",
               "remind me to call mom" in heard.text.lower(), repr(heard.text))
        speaker = pipeline.open_speaker()
        speaker.say("KAREN action check. Everything is working.")
        record("voice", "speaks aloud (you should have heard KAREN)", speaker.finish(timeout=60), speaker.error or "")
        record("voice", "microphone + 'Hey KAREN' + spoken yes/no", None, "needs your voice - see the checklist")

    app.close()
    passed = sum(1 for r in RESULTS if r[2] == "PASS")
    failed = [r for r in RESULTS if r[2] == "FAIL"]
    skipped = sum(1 for r in RESULTS if r[2] == "SKIP")
    print(f"\nRESULT: {passed} passed, {len(failed)} failed, {skipped} need you")
    for f in failed:
        print(f"  FAILED: {f[0]} / {f[1]}")
    (ROOT / "logs").mkdir(exist_ok=True)
    (ROOT / "logs" / "action_check.json").write_text(json.dumps(RESULTS, indent=1), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
