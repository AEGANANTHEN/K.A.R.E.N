"""GUI <-> backend integration tests (PySide6, offscreen, fake AI/voice).

They drive the real MainWindow and assert on the real database/backend state.
Skipped automatically when PySide6 is not installed.
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:  # pragma: no cover
    HAVE_QT = False

from karen.ai import AIConnectionError, AIProvider, AIResponse
from karen.config import load_config
from karen.memory import DatabaseManager


class StreamEcho(AIProvider):
    name, model = "fake", "fake-model"

    def __init__(self):
        self.fail = None

    def is_available(self): return True
    def list_models(self): return [self.model]
    def check_model(self): pass

    def generate(self, messages):
        if self.fail:
            raise self.fail
        return AIResponse(f"Reply to: {messages[-1].content}. Done.", self.model, self.name)


class FakeSpeaker:
    def __init__(self, log): self.log, self.buf = log, ""
    def feed(self, c): self.buf += c
    def say(self, t): self.buf += t
    def finish(self, timeout=None): self.log.append(self.buf); return True
    def stop(self): self.log.append("<stopped>")


class FakePipeline:
    def __init__(self, heard="what time is it", confidence=0.9):
        from karen.voice import Transcription
        self.t = Transcription(heard, confidence, 1, "fake")
        self.spoken, self.listens = [], 0
        self.tts = type("T", (), {"list_voices": lambda s: [], "voice_name": "Fake"})()

    def listen(self, **kw):
        assert kw.get("explicit_user_consent") is True
        self.listens += 1
        return self.t

    def needs_confirmation(self, t): return t.confidence < 0.75
    def open_speaker(self): return FakeSpeaker(self.spoken)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestMainWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qapp = QApplication.instance() or QApplication([])

    def setUp(self):
        from karen.app import KarenApp
        from karen.automation import DesktopActions
        from karen.ui.main_window import MainWindow

        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        (self.home / "report.pdf").write_text("x")
        self.ai = StreamEcho()
        self.pipeline = FakePipeline()
        self.app = KarenApp(load_config(env_file="missing.env", environ={}), provider=self.ai,
                            db=DatabaseManager(self.root / "gui.db"), env={},
                            voice_factory=lambda s: self.pipeline)
        self.launched = []
        self.app.actions = DesktopActions(self.app.session.policy, self.app.session.audit, roots=[self.home],
                                          undo_dir=self.root / "undo", launcher=self.launched.append)
        self.answers = []
        self.win = MainWindow(self.app, check_status=False, confirm=self._confirm)
        self.win.show()

    def _confirm(self, title, text):
        self.answers.append(title)
        return self.allow

    allow = True

    def tearDown(self):
        self.win.close()
        self.app.close()
        self._tmp.cleanup()

    def wait(self, cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.qapp.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        self.fail("condition not reached")

    def texts(self):
        return [(b.role, b.body.text()) for b in self.win.chat.bubbles()]

    # -- chat -------------------------------------------------------------
    def test_send_message_gets_real_backend_reply_and_persists(self):
        self.win.input.setText("Hello KAREN")
        self.win.send_clicked()
        self.wait(lambda: not self.win.busy)
        self.assertIn(("assistant", "Reply to: Hello KAREN. Done."), self.texts())
        cid = self.win.conversation_id
        hist = self.app.session.memory.get_conversation_history(cid)
        self.assertEqual([m.content for m in hist], ["Hello KAREN", "Reply to: Hello KAREN. Done."])
        self.assertEqual(self.win.convo_list.count(), 1)
        # continue the same conversation
        self.win.send_text("again")
        self.wait(lambda: not self.win.busy)
        self.assertEqual(self.win.conversation_id, cid)
        self.assertEqual(len(self.app.session.memory.get_conversation_history(cid)), 4)

    def test_ai_failure_shows_error_and_saves_nothing(self):
        self.ai.fail = AIConnectionError("down")
        self.win.send_text("hello")
        self.wait(lambda: not self.win.busy)
        self.assertEqual(self.texts()[-1][0], "error")
        self.assertEqual(self.app.session.list_conversations(), [])

    def test_open_new_and_delete_conversation(self):
        self.win.send_text("first")
        self.wait(lambda: not self.win.busy)
        cid = self.win.conversation_id
        self.win.new_conversation()
        self.assertIsNone(self.win.conversation_id)
        self.win.convo_list.setCurrentRow(0)
        self.win.open_selected_conversation(self.win.convo_list.item(0))
        self.assertEqual(self.win.conversation_id, cid)
        self.assertIn(("user", "first"), self.texts())
        self.allow = False
        self.win.delete_conversation()
        self.assertEqual(len(self.app.session.list_conversations()), 1)
        self.allow = True
        self.win.delete_conversation()
        self.assertEqual(self.app.session.list_conversations(), [])

    def test_speak_replies_streams_to_speaker(self):
        self.win.speak_check.setChecked(True)
        self.win.send_text("hi")
        self.wait(lambda: not self.win.busy)
        self.assertEqual(self.pipeline.spoken, ["Reply to: hi. Done."])

    # -- local commands & actions --------------------------------------------
    def test_commands_from_chat(self):
        self.win.send_text("remind me to stretch in 20 minutes")
        self.assertIn("I'll remind you to stretch", self.texts()[-1][1])
        self.assertEqual(self.win.rem_list.count(), 1)
        self.win.send_text("is http://paypal-login.verify.top/x safe?")
        self.assertIn("High observed risk", self.texts()[-1][1])
        self.win.send_text("open notepad")
        self.assertEqual(self.answers[-1], "Permission required")
        self.assertEqual(self.launched, [["notepad.exe"]])
        self.allow = False
        self.win.send_text("open calculator")
        self.assertIn("Cancelled", self.texts()[-1][1])
        self.assertEqual(len(self.launched), 1)
        self.win.send_text("find files named report")
        self.wait(lambda: not self.win.busy)
        self.assertIn("report.pdf", self.texts()[-1][1])
        self.assertEqual(self.app.session.list_conversations(), [])  # local commands never hit the AI

    def test_desktop_page(self):
        self.win.show_page("desktop")
        self.win.folder_combo.setCurrentText(str(self.home))
        self.win.run_action(__import__("karen.automation", fromlist=["x"]).ActionRequest(
            "list_directory", {"path": str(self.home)}))
        self.assertEqual(self.win.file_table.item(0, 0).text(), "report.pdf")
        self.assertGreater(self.win.action_history.count(), 0)

    # -- tasks & reminders ------------------------------------------------------
    def test_tasks_page_and_reminder_notification(self):
        self.win.task_title.setText("Write final report")
        self.win.task_priority.setCurrentText("high")
        self.win.add_task()
        self.assertEqual(self.win.task_table.rowCount(), 1)
        tid = self.app.productivity.list_tasks()[0].id
        self.win.task_table.item(0, 0).setCheckState(Qt.Checked)
        self.wait(lambda: self.app.productivity.tasks.get(tid).status == "done")
        self.win.rem_msg.setText("drink water")
        self.win.rem_when.setText("in 1 seconds")
        self.win.add_reminder()
        time.sleep(1.1)
        fired = self.win.check_reminders()
        self.assertEqual([r.message for r in fired], ["drink water"])
        self.assertIn("Reminder: drink water", self.texts()[-1][1])
        self.assertEqual(self.win.check_reminders(), [])
        self.win.show_briefing()
        self.assertIn("briefing", self.win.briefing_text.toPlainText())

    # -- security & documents -----------------------------------------------------
    def test_security_page(self):
        self.win.url_input.setText("https://micros0ft-login.xyz/verify")
        self.win.analyze_url()
        self.assertIn("High observed risk", self.win.url_verdict.text())
        self.assertIn("not visited", self.win.url_details.toPlainText())

    def test_documents_page(self):
        doc = self.root / "notes.txt"
        doc.write_text("The project deadline is 15 January.", encoding="utf-8")
        self.win.open_document(str(doc))
        self.assertIn("notes.txt", self.win.doc_info.text())
        self.win.doc_question.setText("When is the deadline?")
        self.win.ask_document()
        self.wait(lambda: self.win.doc_ask_btn.isEnabled())
        self.assertIn("Question: When is the deadline?", self.win.doc_output.toPlainText())
        self.win.open_document(str(self.root / "missing.pdf"))
        self.assertIn("Cannot read", self.win.doc_info.text())

    # -- voice ----------------------------------------------------------------
    def test_push_to_talk_sends_confident_transcript(self):
        self.win.push_to_talk()
        self.wait(lambda: not self.win.busy and len(self.texts()) >= 3)
        self.assertIn(("user", "what time is it"), self.texts())
        self.assertEqual(self.pipeline.listens, 1)
        self.assertEqual(self.win.mic_pill.text(), "Mic: off")

    def test_push_to_talk_low_confidence_goes_to_input(self):
        self.pipeline.t = type(self.pipeline.t)("wat tym", 0.4, 1, "fake")
        self.win.push_to_talk()
        self.wait(lambda: not self.win.busy)
        self.assertEqual(self.win.input.text(), "wat tym")
        self.assertEqual(self.app.session.list_conversations(), [])

    # -- memory & settings -------------------------------------------------------
    def test_memory_page_and_purge(self):
        self.win.send_text("one")
        self.wait(lambda: not self.win.busy)
        self.win.show_page("memory")
        self.assertIn("1 conversations", self.win.memory_stats.text())
        self.assertGreater(self.win.audit_table.rowCount(), 0)
        self.win.purge_memory()
        self.assertEqual(self.app.session.list_conversations(), [])
        actions = [e.action for e in self.app.session.audit.get_recent_events(limit=50)]
        self.assertIn("purge_all", actions)

    def test_settings_save_writes_env_preserving_other_lines(self):
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            Path(".env").write_text("# my settings\nANTHROPIC_API_KEY=keepme\nKAREN_TTS_RATE=0\n", encoding="utf-8")
            self.win.set_rate.setValue(3)
            self.win.set_personality.setCurrentText("friendly")
            self.win.save_settings()
            text = Path(".env").read_text(encoding="utf-8")
        finally:
            os.chdir(cwd)
        self.assertIn("ANTHROPIC_API_KEY=keepme", text)
        self.assertIn("# my settings", text)
        self.assertIn("KAREN_TTS_RATE=3", text)
        self.assertIn("KAREN_PERSONALITY=friendly", text)
        self.assertEqual(text.count("KAREN_TTS_RATE="), 1)


if __name__ == "__main__":
    unittest.main()
