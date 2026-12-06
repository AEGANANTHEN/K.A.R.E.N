"""Day 8 tests: text-to-speech, speech-to-text, voice pipeline, chat voice
commands, doctor speech checks.

Unit tests use fake PowerShell runners / engines / recorders - no microphone
is opened and nothing is spoken aloud. ``TestWindowsSpeechIntegration`` runs
the REAL built-in Windows engines (synthesize to a WAV file, then transcribe
it) and is skipped automatically where they are unavailable.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from karen.ai import AIProvider, AIResponse
from karen.chat import ChatApp
from karen.config import load_config
from karen.doctor import FAIL, OK, WARN, run_checks
from karen.governance.permissions import PermissionDecision
from karen.memory import DatabaseManager
from karen.session import AssistantSession
from karen.voice import (
    NoSpeechDetectedError,
    SpeechError,
    SpeechTimeoutError,
    SpeechUnavailableError,
    STTEngine,
    Transcription,
    TTSEngine,
    VoiceInfo,
    WindowsSTT,
    WindowsTTS,
    prepare_speech_text,
    validate_wav_file,
)
from karen.voice import _powershell as ps
from karen.voice.pipeline import VoiceError, VoiceErrorKind, VoicePipeline
from karen.voice.recorder import AudioRecordingError, RecordingResult


def _cfg(**env: str):
    return load_config(env_file="definitely-missing.env", environ=env)


def _quiet(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    log.handlers[:] = [logging.NullHandler()]
    log.propagate = False
    return log


def _write_wav(path: Path, seconds: float = 0.5) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x01" * int(16000 * seconds))
    return path


VOICES = [
    {"name": "Microsoft David Desktop", "gender": "Male", "culture": "en-US"},
    {"name": "Microsoft Zira Desktop", "gender": "Female", "culture": "en-US"},
]


class FakeRunner:
    """Records (script, payload, timeout) calls and returns scripted results."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls: list[tuple[str, dict, float]] = []

    def __call__(self, script, payload, timeout):
        self.calls.append((script, payload, timeout))
        result = self.results.pop(0) if self.results else {"ok": True}
        if isinstance(result, BaseException):
            raise result
        return result


# ---------------------------------------------------------------------------
# Text preparation & configuration
# ---------------------------------------------------------------------------

class TestSpeechTextAndConfig(unittest.TestCase):
    def test_prepare_speech_text(self):
        text = "**Hello** _there_!\n```python\nprint(1)\n```\nSee https://example.com/x?y=1 # done\x07"
        out = prepare_speech_text(text, 500)
        self.assertEqual(out, "Hello there ! (code omitted) See link done")
        self.assertEqual(prepare_speech_text("   ", 50), "")
        self.assertEqual(prepare_speech_text(None, 50), "")  # type: ignore[arg-type]

    def test_long_text_cut_at_sentence(self):
        text = "First sentence here. " * 20
        out = prepare_speech_text(text, 100)
        self.assertLessEqual(len(out), 100)
        self.assertTrue(out.endswith("."))

    def test_speech_config(self):
        cfg = _cfg(KAREN_TTS_RATE="3", KAREN_TTS_VOLUME="80", KAREN_KEEP_RECORDINGS="yes",
                   KAREN_SPEAK_REPLIES="true", KAREN_TTS_VOICE="Microsoft Zira Desktop")
        sp = cfg.speech
        self.assertEqual((sp.tts_rate, sp.tts_volume, sp.keep_recordings, sp.speak_replies),
                         (3, 80, True, True))
        self.assertEqual(_cfg().speech.keep_recordings, False)
        for bad in ({"KAREN_TTS_RATE": "11"}, {"KAREN_TTS_VOLUME": "-1"}, {"KAREN_STT_CULTURE": "en US;x"},
                    {"KAREN_SPEECH_TIMEOUT_SECONDS": "0"}, {"KAREN_TTS_RATE": "fast"}):
            with self.assertRaises(ValueError, msg=bad):
                _cfg(**bad)


# ---------------------------------------------------------------------------
# PowerShell runner
# ---------------------------------------------------------------------------

def _b64json(obj) -> str:
    return base64.b64encode(json.dumps(obj).encode()).decode()


class TestPowerShellRunner(unittest.TestCase):
    def test_decode_result(self):
        self.assertEqual(ps.decode_result(_b64json({"a": 1})), {"a": 1})
        with self.assertRaises(SpeechError):
            ps.decode_result("not base64!!")
        with self.assertRaises(SpeechError):
            ps.decode_result(_b64json({"error": "boom"}))
        with self.assertRaises(SpeechUnavailableError):
            ps.decode_result(_b64json({"error": "No recognizer installed for xx-XX"}))

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_data_travels_via_stdin_not_command_line(self):
        evil = "'; Remove-Item C:\\ -Recurse; '"
        done = subprocess.CompletedProcess([], 0, stdout=_b64json({"ok": True}), stderr="")
        with mock.patch.object(ps.subprocess, "run", return_value=done) as run:
            self.assertEqual(ps.run_powershell("Send-Result 1", {"text": evil}, 5), {"ok": True})
        argv = run.call_args.args[0]
        self.assertIn("-EncodedCommand", argv)
        self.assertIn("-NoProfile", argv)
        self.assertFalse(any("Remove-Item" in a for a in argv))
        script = base64.b64decode(argv[-1]).decode("utf-16-le")
        self.assertNotIn("Remove-Item", script)
        sent = json.loads(base64.b64decode(run.call_args.kwargs["input"]))
        self.assertEqual(sent, {"text": evil})

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_runner_errors(self):
        with mock.patch.object(ps.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)):
            with self.assertRaises(SpeechTimeoutError):
                ps.run_powershell("x", {}, 1)
        bad = subprocess.CompletedProcess([], 1, stdout="", stderr="kaput")
        with mock.patch.object(ps.subprocess, "run", return_value=bad):
            with self.assertRaises(SpeechError):
                ps.run_powershell("x", {}, 1)
        with mock.patch.object(ps.subprocess, "run", side_effect=OSError("nope")):
            with self.assertRaises(SpeechUnavailableError):
                ps.run_powershell("x", {}, 1)


# ---------------------------------------------------------------------------
# WindowsTTS / WindowsSTT with fake runners
# ---------------------------------------------------------------------------

class TestWindowsTTS(unittest.TestCase):
    def test_female_voice_selected_by_preference(self):
        tts = WindowsTTS(_cfg(), runner=FakeRunner(VOICES))
        self.assertEqual(tts.select_voice().name, "Microsoft Zira Desktop")
        self.assertEqual(tts.voice_name, "Microsoft Zira Desktop")  # cached: one runner call
        self.assertEqual(len(tts._runner.calls), 1)

    def test_male_preference_and_explicit_voice(self):
        self.assertEqual(WindowsTTS(_cfg(KAREN_PREFERRED_VOICE="male"), runner=FakeRunner(VOICES))
                         .select_voice().name, "Microsoft David Desktop")
        self.assertEqual(WindowsTTS(_cfg(KAREN_TTS_VOICE="microsoft david desktop"), runner=FakeRunner(VOICES))
                         .select_voice().name, "Microsoft David Desktop")
        with self.assertRaises(SpeechError):
            WindowsTTS(_cfg(KAREN_TTS_VOICE="Nobody"), runner=FakeRunner(VOICES)).select_voice()
        with self.assertRaises(SpeechError):
            WindowsTTS(_cfg(), runner=FakeRunner([])).select_voice()

    def test_single_voice_object_and_fallback(self):
        tts = WindowsTTS(_cfg(), runner=FakeRunner(VOICES[0]))
        self.assertEqual(tts.select_voice().name, "Microsoft David Desktop")  # no female installed

    def test_speak_sends_clean_text_as_data(self):
        runner = FakeRunner(VOICES, {"ok": True})
        WindowsTTS(_cfg(KAREN_TTS_RATE="2"), runner=runner).speak("**Hi** `there`; $(Get-Process)")
        script, payload, _ = runner.calls[-1]
        self.assertEqual(payload["voice"], "Microsoft Zira Desktop")
        self.assertEqual(payload["rate"], 2)
        self.assertEqual(payload["path"], "")
        self.assertIn("$(Get-Process)", payload["text"])
        self.assertNotIn("Get-Process", script)

    def test_speak_nothing_and_errors(self):
        with self.assertRaises(SpeechError):
            WindowsTTS(_cfg(), runner=FakeRunner(VOICES)).speak("  ** __ ##  ")  # nothing speakable
        with self.assertRaises(SpeechTimeoutError):
            WindowsTTS(_cfg(), runner=FakeRunner(VOICES, SpeechTimeoutError("slow"))).speak("hello")

    def test_synthesize_requires_output_file(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SpeechError):
                WindowsTTS(_cfg(), runner=FakeRunner(VOICES, {"ok": True})).synthesize_to_wav("hi", Path(d) / "a.wav")


class TestWindowsSTT(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.wav = _write_wav(Path(self._tmp.name) / "in.wav")

    def tearDown(self):
        self._tmp.cleanup()

    def test_transcribe_success(self):
        runner = FakeRunner({"text": " hello   karen ", "confidences": [0.5, 0.7]})
        t = WindowsSTT(_cfg(), runner=runner).transcribe(self.wav)
        self.assertEqual((t.text, t.confidence, t.segments), ("hello karen", 0.6, 2))
        self.assertEqual(runner.calls[0][1], {"path": str(self.wav.resolve()), "culture": "en-US"})

    def test_single_confidence_value_and_no_speech(self):
        t = WindowsSTT(_cfg(), runner=FakeRunner({"text": "hi", "confidences": 0.9})).transcribe(self.wav)
        self.assertEqual(t.confidence, 0.9)
        with self.assertRaises(NoSpeechDetectedError):
            WindowsSTT(_cfg(), runner=FakeRunner({"text": "", "confidences": []})).transcribe(self.wav)

    def test_invalid_wav_rejected_before_running(self):
        bad = Path(self._tmp.name) / "bad.wav"
        bad.write_bytes(b"nope")
        runner = FakeRunner()
        with self.assertRaises(SpeechError):
            WindowsSTT(_cfg(), runner=runner).transcribe(bad)
        self.assertEqual(runner.calls, [])

    def test_availability(self):
        self.assertTrue(WindowsSTT(_cfg(), runner=FakeRunner({"cultures": ["en-US"]})).is_available())
        self.assertTrue(WindowsSTT(_cfg(), runner=FakeRunner({"cultures": "en-US"})).is_available())
        self.assertFalse(WindowsSTT(_cfg(KAREN_STT_CULTURE="de-DE"),
                                    runner=FakeRunner({"cultures": ["en-US"]})).is_available())
        self.assertFalse(WindowsSTT(_cfg(), runner=FakeRunner(SpeechUnavailableError("x"))).is_available())


# ---------------------------------------------------------------------------
# Voice pipeline with fakes
# ---------------------------------------------------------------------------

class FakeRecorder:
    def __init__(self, folder: Path, fail: BaseException | None = None):
        self.folder, self.fail, self.calls = folder, fail, []

    def record(self, *, duration_seconds=None, output_path=None, explicit_user_consent=False):
        self.calls.append((duration_seconds, explicit_user_consent))
        if self.fail:
            raise self.fail
        path = _write_wav(self.folder / f"rec{len(self.calls)}.wav")
        return RecordingResult(path, None, 16000, 1, 2, 0.5, 8000, path.stat().st_size, "now")  # type: ignore[arg-type]


class FakeSTT(STTEngine):
    name = "fake-stt"

    def __init__(self, text="What time is it", fail=None):
        self.text, self.fail, self.paths = text, fail, []

    def is_available(self): return True

    def transcribe(self, wav_path):
        self.paths.append(Path(wav_path))
        if self.fail:
            raise self.fail
        return Transcription(self.text, 0.8, 1, self.name)


class FakeTTS(TTSEngine):
    name = "fake-tts"

    def __init__(self, fail=None):
        self.fail, self.spoken = fail, []

    def list_voices(self): return [VoiceInfo("Fake Female", "Female", "en-US")]

    @property
    def voice_name(self): return "Fake Female"

    def speak(self, text):
        if self.fail:
            raise self.fail
        self.spoken.append(text)

    def synthesize_to_wav(self, text, path): raise NotImplementedError


class EchoProvider(AIProvider):
    name, model = "fake", "fake-model"

    def is_available(self): return True
    def list_models(self): return [self.model]
    def check_model(self): pass
    def generate(self, messages): return AIResponse(f"You said: {messages[-1].content}", self.model, self.name)


class _VoiceCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def session(self, **env):
        return AssistantSession.create(config=_cfg(**env), db=DatabaseManager(self.root / "v.db"),
                                       ai=EchoProvider(), logger=_quiet("karen.test.d8"))

    def pipeline(self, s, stt=None, tts=None, recorder=None):
        return VoicePipeline(s, stt=stt or FakeSTT(), tts=tts if tts is not None else FakeTTS(),
                             recorder=recorder or FakeRecorder(self.root / "rec"),
                             logger=_quiet("karen.test.d8.pipe"))


class TestVoicePipeline(_VoiceCase):
    def test_full_turn_transcribes_answers_speaks_and_deletes_recording(self):
        with self.session() as s:
            stt, tts, rec = FakeSTT(), FakeTTS(), FakeRecorder(self.root / "rec")
            result = self.pipeline(s, stt, tts, rec).run_turn(explicit_user_consent=True, duration_seconds=2)
            self.assertEqual(rec.calls, [(2, True)])
            self.assertEqual(result.transcription.text, "What time is it")
            self.assertEqual(result.response.ai_response, "You said: What time is it")
            self.assertTrue(result.spoken)
            self.assertEqual(tts.spoken, ["You said: What time is it"])
            self.assertFalse(stt.paths[0].exists())
            hist = s.memory.get_conversation_history(result.response.conversation_id)
            self.assertEqual([m.content for m in hist], ["What time is it", "You said: What time is it"])

    def test_consent_required(self):
        with self.session() as s:
            rec = FakeRecorder(self.root / "rec")
            with self.assertRaises(VoiceError) as cm:
                self.pipeline(s, recorder=rec).listen()
            self.assertEqual(cm.exception.kind, VoiceErrorKind.NO_CONSENT)
            self.assertEqual(rec.calls, [])
            ev = [e for e in s.audit.get_recent_events(limit=50) if e.category == "voice"]
            self.assertEqual(ev[0].decision, PermissionDecision.PENDING_CONFIRMATION)

    def test_keep_recordings_option(self):
        with self.session(KAREN_KEEP_RECORDINGS="true") as s:
            stt = FakeSTT()
            self.pipeline(s, stt=stt).listen(explicit_user_consent=True)
            self.assertTrue(stt.paths[0].exists())

    def test_no_speech_and_stt_failures_delete_recording(self):
        cases = [(NoSpeechDetectedError("x"), VoiceErrorKind.NO_SPEECH),
                 (SpeechUnavailableError("x"), VoiceErrorKind.STT_UNAVAILABLE),
                 (SpeechError("x"), VoiceErrorKind.STT_FAILED)]
        for exc, kind in cases:
            with self.subTest(kind=kind), self.session() as s:
                stt = FakeSTT(fail=exc)
                with self.assertRaises(VoiceError) as cm:
                    self.pipeline(s, stt=stt).listen(explicit_user_consent=True)
                self.assertEqual(cm.exception.kind, kind)
                self.assertFalse(stt.paths[0].exists())
                self.assertEqual(s.memory.get_recent_conversations(), [])

    def test_recording_failure(self):
        with self.session() as s:
            rec = FakeRecorder(self.root / "rec", fail=AudioRecordingError("mic busy"))
            with self.assertRaises(VoiceError) as cm:
                self.pipeline(s, recorder=rec).listen(explicit_user_consent=True)
            self.assertEqual(cm.exception.kind, VoiceErrorKind.RECORDING)

    def test_tts_failure_keeps_saved_turn(self):
        with self.session() as s:
            result = self.pipeline(s, tts=FakeTTS(fail=SpeechError("audio device busy"))).run_turn(
                explicit_user_consent=True)
            self.assertFalse(result.spoken)
            self.assertIn("audio device busy", result.speak_error)
            self.assertEqual(len(result.response.history), 2)

    def test_declined_confirmation_sends_nothing(self):
        with self.session() as s:
            result = self.pipeline(s).run_turn(explicit_user_consent=True, confirm=lambda t: False)
            self.assertIsNone(result.response)
            self.assertEqual(s.memory.get_recent_conversations(), [])

    def test_speak_without_tts(self):
        with self.session() as s:
            spoken, err = VoicePipeline(s, stt=FakeSTT(), tts=None,
                                        recorder=FakeRecorder(self.root)).speak("hi")
            self.assertFalse(spoken)
            self.assertIn("not configured", err)

    def test_governance_and_audit_privacy(self):
        with self.session() as s:
            self.pipeline(s, stt=FakeSTT("SECRETSPOKENWORDS")).run_turn(explicit_user_consent=True)
            events = s.audit.get_recent_events(limit=100)
            actions = {(e.category, e.action, e.decision) for e in events}
            for action in ("record_audio", "transcribe", "speak", "transcribe_result"):
                self.assertIn(("voice", action, PermissionDecision.ALLOWED), actions)
            self.assertNotIn("SECRETSPOKENWORDS", json.dumps([str(e) for e in events]))


# ---------------------------------------------------------------------------
# Chat voice commands
# ---------------------------------------------------------------------------

class TestChatVoiceCommands(_VoiceCase):
    def run_chat(self, lines, *, stt=None, tts=None, factory=None, speak=False):
        inputs = iter(lines)
        out: list[str] = []
        # Day 8 behaviour: always confirm before sending (Day 9 default is "auto").
        with self.session(KAREN_VOICE_CONFIRM="always") as s:
            pipe_factory = factory or (lambda: self.pipeline(s, stt=stt, tts=tts))
            app = ChatApp(s, s.config, input_fn=lambda _p: next(inputs), write=out.append,
                          voice_factory=pipe_factory, speak_replies=speak, stream=False)
            app.run()
            convos = s.list_conversations()
        return "".join(out), convos

    def test_voice_turn_with_confirmation_and_speech(self):
        tts = FakeTTS()
        out, convos = self.run_chat(["/speak on", "/voice 3", "", "", "exit"], tts=tts)
        self.assertIn('Heard (confidence 0.80): "What time is it"', out)
        self.assertIn("KAREN : You said: What time is it", out)
        self.assertEqual(tts.spoken, ["You said: What time is it"])
        self.assertEqual(convos[0].message_count, 2)

    def test_voice_cancel_and_discard(self):
        out, convos = self.run_chat(["/voice", "cancel", "/voice", "", "n", "exit"])
        self.assertIn("Recording cancelled.", out)
        self.assertIn("Discarded.", out)
        self.assertEqual(convos, [])

    def test_voice_bad_length_and_errors(self):
        out, _ = self.run_chat(["/voice 99", "/voice abc", "/voice", "", "exit"],
                               stt=FakeSTT(fail=NoSpeechDetectedError("x")))
        self.assertIn("between 0 and 30", out)
        self.assertIn("Use /voice", out)
        self.assertIn("didn't catch any speech", out)

    def test_voices_and_speak_toggle(self):
        out, _ = self.run_chat(["/voices", "/speak", "/speak off", "hello", "exit"])
        self.assertIn("* Fake Female", out)
        self.assertIn("Speaking replies is off", out)

    def test_voice_unavailable_is_friendly(self):
        def broken():
            raise SpeechUnavailableError("Built-in speech requires Windows")
        out, _ = self.run_chat(["/voice", "/speak on", "hi", "exit"], factory=broken)
        self.assertIn("Voice features are unavailable", out)
        self.assertIn("KAREN : You said: hi", out)


# ---------------------------------------------------------------------------
# Doctor speech checks
# ---------------------------------------------------------------------------

class _OkProvider:
    def __call__(self, _c): return self
    def is_available(self): return True
    def check_model(self): pass
    def close(self): pass


class TestDoctorSpeech(unittest.TestCase):
    def checks(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            cfg = load_config(env_file=Path(d) / ".env", environ={"KAREN_DB_PATH": str(Path(d) / "k.db")})
            res = run_checks(cfg, env_file=Path(d) / ".env", provider_factory=_OkProvider(),
                             include_speech=True, **kw)
        return {r.name: r for r in res}

    def test_all_speech_ok(self):
        r = self.checks(tts_factory=lambda c: WindowsTTS(c, runner=FakeRunner(VOICES)),
                        stt_factory=lambda c: WindowsSTT(c, runner=FakeRunner({"cultures": ["en-US"]})),
                        mic_probe=lambda: VoiceInfo("Test Mic", "", ""))
        self.assertEqual(r["Text-to-speech"].status, OK)
        self.assertIn("Zira", r["Text-to-speech"].detail)
        self.assertEqual(r["Speech recognition"].status, OK)
        self.assertEqual(r["Microphone"].status, OK)

    def test_speech_problems_reported(self):
        r = self.checks(tts_factory=lambda c: WindowsTTS(c, runner=FakeRunner([])),
                        stt_factory=lambda c: WindowsSTT(c, runner=FakeRunner({"cultures": []})),
                        mic_probe=lambda: None)
        self.assertEqual(r["Text-to-speech"].status, FAIL)
        self.assertEqual(r["Speech recognition"].status, FAIL)
        self.assertEqual(r["Microphone"].status, WARN)

    def test_speech_checks_off_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = load_config(env_file=Path(d) / ".env", environ={"KAREN_DB_PATH": str(Path(d) / "k.db")})
            names = {r.name for r in run_checks(cfg, env_file=Path(d) / ".env", provider_factory=_OkProvider())}
        self.assertNotIn("Text-to-speech", names)


# ---------------------------------------------------------------------------
# REAL Windows engines (no microphone, no audible output)
# ---------------------------------------------------------------------------

def _windows_speech_available() -> bool:
    if os.name != "nt":
        return False
    try:
        return WindowsSTT(_cfg()).is_available()
    except Exception:  # noqa: BLE001
        return False


@unittest.skipUnless(_windows_speech_available(), "built-in Windows speech not available")
class TestWindowsSpeechIntegration(unittest.TestCase):
    def test_real_female_voice_round_trip(self):
        cfg = _cfg()
        tts = WindowsTTS(cfg)
        self.assertEqual(tts.select_voice().gender, "Female")
        with tempfile.TemporaryDirectory() as d:
            wav = tts.synthesize_to_wav("Please tell me a joke about computers.", Path(d) / "rt.wav")
            info = validate_wav_file(wav, expected_sample_rate=16000, expected_channels=1)
            self.assertGreater(info["duration_seconds"], 1.0)
            text = WindowsSTT(cfg).transcribe(wav).text.lower()
        self.assertIn("joke", text)
        self.assertIn("computer", text)

    def test_real_silence_has_no_speech(self):
        with tempfile.TemporaryDirectory() as d:
            wav = Path(d) / "silence.wav"
            with wave.open(str(wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x00\x00" * 16000)
            with self.assertRaises(NoSpeechDetectedError):
                WindowsSTT(_cfg()).transcribe(wav)


if __name__ == "__main__":
    unittest.main()
