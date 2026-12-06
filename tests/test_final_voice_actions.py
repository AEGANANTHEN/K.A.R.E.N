"""Tests for the "Hey KAREN, do things on my PC" upgrade: new safe actions, voice
confirmation, voice-routed commands and Whisper accuracy settings.

Fakes only: no browser opens, the PC is not locked, nothing is recorded or spoken.
"""

from __future__ import annotations

import logging
import tempfile
import unittest
import wave
from dataclasses import dataclass
from pathlib import Path

from karen.ai import AIProvider, AIResponse
from karen.app import KarenApp
from karen.automation import ActionRequest, DesktopActions, parse_intent
from karen.chat import ChatApp
from karen.commands import route_command
from karen.config import load_config
from karen.governance.permissions import PermissionDecision
from karen.memory import DatabaseManager
from karen.voice import Transcription, WhisperSTT
from karen.voice.pipeline import VoiceError, VoiceErrorKind, parse_yes_no
from karen.voice.whisper_stt import DEFAULT_HOTWORDS


def _cfg(**env):
    return load_config(env_file="definitely-missing.env", environ=env)


class Echo(AIProvider):
    name, model = "fake", "fake"

    def is_available(self): return True
    def list_models(self): return []
    def check_model(self): pass
    def generate(self, m): return AIResponse(f"AI: {m[-1].content}", "fake", "fake")


class _AppCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "Documents").mkdir()
        self.app = KarenApp(_cfg(), provider=Echo(), db=DatabaseManager(self.root / "a.db"), env={})
        self.opened, self.locked, self.launched = [], [], []
        self.app.actions = DesktopActions(
            self.app.session.policy, self.app.session.audit, roots=[self.root / "Documents"],
            undo_dir=self.root / "undo", browser=self.opened.append, url_checker=self.app.guardian.analyze,
            locker=lambda: self.locked.append(True), launcher=self.launched.append)

    def tearDown(self):
        self.app.close()
        self._tmp.cleanup()


class TestNewActions(_AppCase):
    def test_websites_checked_by_url_guardian(self):
        prompts = []
        yes = lambda r: prompts.append(r.describe()) or True  # noqa: E731
        self.assertIn("Opened https://www.youtube.com", route_command(self.app, "open youtube", yes).text)
        blocked = route_command(self.app, "go to http://paypal-login-verify.secure-account.xyz/update", yes)
        self.assertIn("won't open", blocked.text)
        route_command(self.app, "open paypa1.com", yes)
        self.assertIn("WARNING", prompts[-1])
        self.assertEqual(self.opened, ["https://www.youtube.com", "https://paypa1.com"])
        self.assertEqual(len(prompts), 2)  # the blocked site never even asked

    def test_only_http_urls_and_declines(self):
        da = self.app.actions
        for bad in ("javascript:alert(1)", "file:///C:/Windows", "ftp://x.example.com", "not a url", ""):
            self.assertFalse(da.run(ActionRequest("open_website", {"url": bad}), lambda r: True).success, bad)
        self.assertFalse(da.run(ActionRequest("open_website", {"url": "github.com"}), lambda r: False).success)
        self.assertEqual(self.opened, [])

    def test_web_search_note_lock(self):
        yes = lambda r: True  # noqa: E731
        route_command(self.app, "google best laptops under 60000", yes)
        self.assertEqual(self.opened, ["https://www.google.com/search?q=best+laptops+under+60000"])
        route_command(self.app, "take a note: submit lab record", yes)
        route_command(self.app, "write down call the professor", yes)
        note = next((self.root / "Documents" / "KAREN Notes").glob("notes-*.txt")).read_text(encoding="utf-8")
        self.assertIn("submit lab record", note)
        self.assertIn("call the professor", note)  # appended, not overwritten
        self.assertIn("Not done", route_command(self.app, "lock my pc", lambda r: False).text)
        self.assertEqual(self.locked, [])
        route_command(self.app, "lock my pc", yes)
        self.assertEqual(self.locked, [True])
        decisions = {(e.action, e.decision) for e in self.app.session.audit.get_recent_events(limit=60)
                     if e.category == "automation"}
        self.assertIn(("lock_screen", PermissionDecision.DENIED), decisions)
        self.assertIn(("lock_screen", PermissionDecision.ALLOWED), decisions)

    def test_time_and_date_answered_locally(self):
        self.assertTrue(route_command(self.app, "what time is it?", lambda r: True).text.startswith("It's "))
        self.assertTrue(route_command(self.app, "Hey Karen, what's the date today", lambda r: True)
                        .text.startswith("Today is "))

    def test_intents(self):
        cases = {"search the web for python books": ("web_search", {"query": "python books"}),
                 "Hey Karen open github.com": ("open_website", {"url": "github.com"}),
                 "lock the computer": ("lock_screen", {}),
                 "make a note that the exam is on friday": ("take_note", {"text": "the exam is on friday"}),
                 "search for invoice in downloads": ("search_files", {"query": "invoice", "root": "downloads"}),
                 # regression: used to be parsed as "open the file named 'explorer'"
                 "open file explorer": ("open_app", {"app": "file explorer"}),
                 "open file report.pdf": ("open_file", {"path": "report.pdf"})}
        for text, (action, params) in cases.items():
            req = parse_intent(text)
            self.assertEqual((req.action, req.params), (action, params), text)


class TestYesNo(unittest.TestCase):
    def test_parse(self):
        for t in ("Yes.", "yeah go ahead", "Sure!", "okay do it", "yes please"):
            self.assertIs(parse_yes_no(t), True, t)
        for t in ("No.", "no thanks", "Yes, no wait", "cancel that", "Sure, but wait", "I don't know", "stop"):
            self.assertIs(parse_yes_no(t), False, t)
        for t in ("maybe", "", "banana"):
            self.assertIsNone(parse_yes_no(t), t)


class FakeSpeaker:
    def __init__(self, log): self.log = log
    def say(self, t): self.log.append(t)
    def feed(self, t): self.log.append(t)
    def finish(self, timeout=None): return True
    def stop(self): pass


class ScriptedVoice:
    """Pipeline stand-in: listen() returns scripted answers; None = silence."""

    def __init__(self, answers, confidence=0.95):
        from karen.voice.pipeline import VoicePipeline
        self.answers, self.spoken, self.listens = list(answers), [], 0
        self.confidence = confidence
        self.confirm_by_voice = VoicePipeline.confirm_by_voice.__get__(self)
        self.tts = None

    def open_speaker(self):
        return FakeSpeaker(self.spoken)

    def listen(self, **kw):
        assert kw["explicit_user_consent"] is True
        self.listens += 1
        if not self.answers:
            raise VoiceError(VoiceErrorKind.NO_SPEECH, "silence")
        a = self.answers.pop(0)
        if a is None:
            raise VoiceError(VoiceErrorKind.NO_SPEECH, "silence")
        return Transcription(a, self.confidence, 1, "fake")

    def needs_confirmation(self, t):
        return False


class TestVoiceConfirmation(unittest.TestCase):
    def test_confirm_by_voice(self):
        self.assertTrue(ScriptedVoice(["Yes please"]).confirm_by_voice("Open Notepad?"))
        self.assertFalse(ScriptedVoice(["No"]).confirm_by_voice("Open Notepad?"))
        self.assertFalse(ScriptedVoice([None]).confirm_by_voice("Open Notepad?"))
        v = ScriptedVoice(["banana", "pizza"])
        self.assertFalse(v.confirm_by_voice("Open Notepad?"))
        self.assertEqual(v.listens, 2)
        self.assertIn("Sorry, please say yes or no.", v.spoken)
        v = ScriptedVoice(["hmm", "yes"])
        self.assertTrue(v.confirm_by_voice("Open Notepad?"))


class TestHandsFreeCommands(_AppCase):
    def run_talk(self, voice_answers, typed=("", "exit")):
        inputs = iter(typed)
        out: list[str] = []
        voice = ScriptedVoice(voice_answers)
        chat = ChatApp(self.app.session, self.app.config, input_fn=lambda _p: next(inputs), write=out.append,
                       voice_factory=lambda: voice, stream=False,
                       command_handler=lambda text, vc=None: self.app.handle_command(text, vc or (lambda r: False)))
        chat.cmd_talk("")
        return "".join(out), voice

    def test_spoken_command_with_spoken_yes(self):
        out, voice = self.run_talk(["open notepad", "yes", "stop listening"])
        self.assertEqual(self.launched, [["notepad.exe"]])
        self.assertIn("Do you want me to open the application 'Notepad'? Please say yes or no.", out)
        self.assertIn("Opened Notepad", out)

    def test_spoken_command_with_no_or_silence_does_nothing(self):
        self.run_talk(["open notepad", "no", "stop listening"])
        self.run_talk(["lock my pc", None, None])
        self.assertEqual(self.launched, [])
        self.assertEqual(self.locked, [])

    def test_spoken_reminder_and_question(self):
        out, voice = self.run_talk(["remind me to drink water in 10 minutes", "what is two plus two",
                                    "stop listening"])
        self.assertEqual(len(self.app.productivity.list_reminders()), 1)
        self.assertIn("AI: what is two plus two", out)


# ---------------------------------------------------------------------------
# Whisper accuracy settings
# ---------------------------------------------------------------------------

@dataclass
class Seg:
    text: str
    avg_logprob: float = -0.1
    no_speech_prob: float = 0.0


class CaptureModel:
    def __init__(self):
        self.audio, self.kw = None, None

    def transcribe(self, audio, **kw):
        self.audio, self.kw = audio, kw
        return iter([Seg("Hey KAREN")]), None


class TestWhisperSettings(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def model_dir(self, name):
        d = self.root / "whisper" / name
        d.mkdir(parents=True)
        (d / "model.bin").write_bytes(b"x")
        (d / "config.json").write_text("{}")
        return d

    def wav(self, amplitude):
        import math
        p = self.root / f"a{amplitude}.wav"
        with wave.open(str(p), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000)
            wf.writeframes(b"".join(int(amplitude * math.sin(i / 5)).to_bytes(2, "little", signed=True)
                                    for i in range(8000)))
        return p

    def test_fallback_to_installed_model(self):
        base = self.model_dir("base.en")
        eng = WhisperSTT(_cfg(KAREN_WHISPER_MODEL_DIR=str(self.root / "whisper" / "small.en")))
        self.assertEqual(eng.model_dir, base)
        small = self.model_dir("small.en")
        eng = WhisperSTT(_cfg(KAREN_WHISPER_MODEL_DIR=str(self.root / "whisper" / "small.en")))
        self.assertEqual(eng.model_dir, small)

    def test_hotwords_and_quiet_audio_normalised(self):
        self.model_dir("small.en")
        model = CaptureModel()
        eng = WhisperSTT(_cfg(KAREN_WHISPER_MODEL_DIR=str(self.root / "whisper" / "small.en")),
                         model_factory=lambda p: model)
        self.assertEqual(eng.transcribe(self.wav(800)).text, "Hey KAREN")
        self.assertEqual(model.kw["hotwords"], DEFAULT_HOTWORDS)
        self.assertTrue(model.kw["vad_filter"])
        peak = float(abs(model.audio).max())
        self.assertAlmostEqual(peak, 800 / 32768 * 8.0, places=3)  # quiet input boosted (max gain 8x)
        eng.transcribe(self.wav(20000))
        self.assertAlmostEqual(float(abs(model.audio).max()), 0.7, places=3)  # moderate input raised to target
        eng.transcribe(self.wav(28000))
        self.assertAlmostEqual(float(abs(model.audio).max()), 28000 / 32768, places=3)  # loud input untouched
        custom = WhisperSTT(_cfg(KAREN_WHISPER_MODEL_DIR=str(self.root / "whisper" / "small.en"),
                                 KAREN_WHISPER_HOTWORDS="Akash, KAREN"), model_factory=lambda p: model)
        custom.transcribe(self.wav(5000))
        self.assertEqual(model.kw["hotwords"], "Akash, KAREN")


if __name__ == "__main__":
    unittest.main()
