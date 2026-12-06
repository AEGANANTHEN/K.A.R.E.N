"""MANUAL: launch the real KAREN window with the real backend (real Ollama) on a
temporary database, run a few real interactions, and save screenshots.

    .\\.venv\\Scripts\\python.exe tests\\manual_gui_check.py [output_dir]

Nothing is spoken, recorded, opened or moved; the window closes by itself.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from karen.app import KarenApp  # noqa: E402
from karen.config import load_config  # noqa: E402
from karen.memory import DatabaseManager  # noqa: E402
from karen.ui.main_window import MainWindow  # noqa: E402


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    qapp = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp())
    app = KarenApp(load_config(env_file=ROOT / ".env"), db=DatabaseManager(tmp / "gui_check.db"))
    win = MainWindow(app, confirm=lambda title, text: False)  # decline every permission prompt
    win.show()
    results = []

    def pump(cond, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            qapp.processEvents()
            if cond():
                return True
            time.sleep(0.02)
        return False

    def check(name, ok):
        results.append(ok)
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")

    pump(lambda: "AI: ready" in win.model_pill.text() or "unavailable" in win.model_pill.text(), 30)
    check(f"window launched; status pill = {win.model_pill.text()!r}", "AI: ready" in win.model_pill.text())

    win.send_text("Hello KAREN! Introduce yourself in two short sentences.")
    t0 = time.monotonic()
    ok = pump(lambda: not win.busy, 240)
    reply = win.chat.bubbles()[-1].body.text()
    print(f"     real reply after {time.monotonic() - t0:.1f}s: {reply[:160]!r}")
    check("real local AI reply shown in the chat", ok and win.chat.bubbles()[-1].role == "assistant" and len(reply) > 10)
    cid = win.conversation_id
    check("conversation persisted in SQLite",
          cid is not None and len(app.session.memory.get_conversation_history(cid)) == 2)
    win.send_text("What did I just ask you?")
    pump(lambda: not win.busy, 240)
    print(f"     follow-up reply: {win.chat.bubbles()[-1].body.text()[:160]!r}")
    win.send_text("remind me to rehearse the demo in 45 minutes")
    win.send_text("add task: record the final demo video")
    win.send_text("open notepad")  # declined by the test -> nothing opens
    check("permission prompt declined -> nothing opened", "Cancelled" in win.chat.bubbles()[-1].body.text())
    pump(lambda: False, 1.0)  # let the bubble fade-in animations finish
    win.grab().save(str(out / "01_chat.png"))

    win.show_page("tasks")
    win.show_briefing()
    qapp.processEvents()
    check("task and reminder visible on Tasks page", win.task_table.rowCount() == 1 and win.rem_list.count() == 1)
    win.grab().save(str(out / "02_tasks.png"))

    win.show_page("security")
    win.url_input.setText("http://paypal-login-verify.secure-account.xyz/update")
    win.analyze_url()
    qapp.processEvents()
    check("URL guardian verdict shown", "High observed risk" in win.url_verdict.text())
    win.grab().save(str(out / "03_security.png"))

    win.show_page("docs")
    win.open_document(str(ROOT / "docs" / "KAREN_Day9_Final_Audit_Report.pdf"))
    pump(lambda: "Unavailable" in win.vision_status.text() or "Ready" in win.vision_status.text(), 15)
    check("PDF loaded on Documents page", "KAREN_Day9" in win.doc_info.text())
    check(f"vision status honest: {win.vision_status.text()[:70]!r}", bool(win.vision_status.text()))
    win.grab().save(str(out / "04_documents.png"))

    win.show_page("desktop")
    win.grab().save(str(out / "05_desktop.png"))
    win.show_page("memory")
    qapp.processEvents()
    check("audit log populated", win.audit_table.rowCount() > 5)
    win.grab().save(str(out / "06_memory_audit.png"))
    win.show_page("settings")
    pump(lambda: win.set_voice.count() > 1, 20)
    win.grab().save(str(out / "07_settings.png"))
    win.show_page("chat")
    win.close()
    app.close()
    print(f"\nGUI check: {sum(results)}/{len(results)} passed; screenshots in {out}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
