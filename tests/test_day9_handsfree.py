"""Day 9 tests: end-of-speech detection, record-until-silence, sentence-by-sentence
streaming speech, auto-send policy and hands-free /talk mode.

Fake microphones/engines are used throughout; nothing is recorded or played.
The Windows integration class runs the REAL persistent synthesizer at volume 0
and the REAL detector on Zira-generated speech; it is skipped elsewhere.
"""

from __future__ import annotations

import base64
import json
import logging
import math
import os
import queue
import random
import tempfile
import threading
import time
import unittest
import wave
from array import array
from pathlib import Path

from karen.ai import AIProvider, AIResponse
from karen.chat import ChatApp, is_stop_phrase
from karen.config import AudioConfig, load_config
from karen.memory import DatabaseManager
from karen.session import AssistantSession
from karen.voice import SpeechError, SpeechTimeoutError, STTEngine, Transcription, TTSEngine, VoiceInfo
from karen.voice.pipeline import VoiceError, VoiceErrorKind, VoicePipeline
from karen.voice.recorder import AudioRecorder, AudioRecordingError, RecordingResult
from karen.voice.speaker import PowerShellSpeechServer, SentenceSplitter, StreamingSpeaker
from karen.voice.vad import EndpointDetector, VADSettings, frame_rms

from test_day4_audio import _FakeAudioBackend  # Day 4 fake sounddevice (device discovery)

RATE = 16000
random.seed(7)


def _cfg(**env):
    return load_config(env_file="definitely-missing.env", environ=env)


def _quiet(name):
    log = logging.getLogger(name)
    log.handlers[:] = [logging.NullHandler()]
    log.propagate = False
    return log


def tone(seconds, amp=3000, freq=220):
    n = int(RATE * seconds)
    return array("h", (int(amp * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n))).tobytes()


def noise(seconds, amp=60):
    return array("h", (random.randint(-amp, amp) for _ in range(int(RATE * seconds)))).tobytes()


def feed_all(det, pcm, chunk=3200):
    """Feed in mic-sized chunks; return seconds consumed when the detector finished."""
    t = 0.0
    for i in range(0, len(pcm), chunk):
        piece = pcm[i:i + chunk]
        t += len(piece) / (2 * RATE)
        if det.feed(piece):
            return t
    return None


# ---------------------------------------------------------------------------
# End-of-speech detector
# ---------------------------------------------------------------------------

class TestEndpointDetector(unittest.TestCase):
    def test_rms(self):
        self.assertEqual(frame_rms(b""), 0.0)
        self.assertAlmostEqual(frame_rms(array("h", [3, -3, 3, -3]).tobytes()), 3.0)

    def test_speech_then_silence_ends_after_silence_window(self):
        det = EndpointDetector()
        stop = feed_all(det, noise(0.5) + tone(1.5) + noise(3.0))
        self.assertEqual(det.end_reason, "silence")
        self.assertTrue(det.speech_started)
        self.assertAlmostEqual(stop, 0.5 + 1.5 + 0.9, delta=0.15)
        self.assertGreater(det.speech_seconds, 1.3)

    def test_speaking_immediately(self):
        det = EndpointDetector()
        stop = feed_all(det, tone(1.0) + noise(2.0))
        self.assertEqual(det.end_reason, "silence")
        self.assertAlmostEqual(stop, 1.9, delta=0.15)

    def test_pause_between_words_does_not_end_turn(self):
        det = EndpointDetector()
        stop = feed_all(det, noise(0.4) + tone(0.6) + noise(0.5) + tone(0.6) + noise(2.0))
        self.assertAlmostEqual(stop, 0.4 + 0.6 + 0.5 + 0.6 + 0.9, delta=0.15)

    def test_no_speech_timeout(self):
        det = EndpointDetector(settings=VADSettings(no_speech_timeout=2.0))
        stop = feed_all(det, noise(5.0))
        self.assertEqual(det.end_reason, "no_speech")
        self.assertAlmostEqual(stop, 2.0, delta=0.15)

    def test_short_click_is_not_speech(self):
        det = EndpointDetector(settings=VADSettings(no_speech_timeout=2.0))
        feed_all(det, noise(0.5) + tone(0.06) + noise(3.0))
        self.assertEqual(det.end_reason, "no_speech")

    def test_noisy_room_raises_threshold(self):
        quiet, loud = EndpointDetector(), EndpointDetector()
        feed_all(quiet, noise(0.4, 60) + tone(1.0, 6000) + noise(2.0, 60))
        feed_all(loud, noise(0.4, 700) + tone(1.0, 6000) + noise(2.0, 700))
        self.assertGreater(loud.threshold, quiet.threshold)
        self.assertEqual(loud.end_reason, "silence")

    def test_odd_chunk_sizes(self):
        det = EndpointDetector()
        stop = feed_all(det, noise(0.4) + tone(1.0) + noise(2.0), chunk=777)
        self.assertEqual(det.end_reason, "silence")
        self.assertIsNotNone(stop)

    def test_settings_validation(self):
        for bad in ({"silence_seconds": 0.05}, {"no_speech_timeout": 0.5}, {"frame_ms": 25},
                    {"min_threshold": 0}, {"min_threshold": 3000, "max_threshold": 100}):
            with self.assertRaises(ValueError, msg=bad):
                VADSettings(**bad)


# ---------------------------------------------------------------------------
# Recorder: record_until_silence with a fake streaming microphone
# ---------------------------------------------------------------------------

class _ScriptedStream:
    def __init__(self, callback, pcm, chunk=3200):
        self.callback, self.pcm, self.chunk = callback, pcm, chunk
        self.stopped = self.closed = False
        self._thread = None
        self.tail = None

    def start(self):
        def run():
            for i in range(0, len(self.pcm), self.chunk):
                if self.stopped:
                    return
                piece = self.pcm[i:i + self.chunk]
                self.callback(piece, len(piece) // 2, None, None)
                time.sleep(0.002)
            tail = self.tail if self.tail is not None else b"\x00\x00" * (self.chunk // 2)
            while not self.stopped:  # keep "recording" the tail in real time until stopped
                self.callback(tail, len(tail) // 2, None, None)
                time.sleep(len(tail) / (2 * RATE))
        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


class ScriptedMicBackend(_FakeAudioBackend):
    def __init__(self, pcm, tail=None):
        super().__init__()
        self.pcm, self.tail = pcm, tail

    def RawInputStream(self, *, samplerate, channels, dtype, device, callback):  # noqa: N802
        self.last_stream = _ScriptedStream(callback, self.pcm)
        self.last_stream.tail = self.tail
        return self.last_stream


class TestRecordUntilSilence(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def recorder(self, pcm, **audio):
        cfg = AudioConfig(output_dir=self.root, max_duration_seconds=audio.get("max", 30.0))
        return AudioRecorder(cfg, backend=ScriptedMicBackend(pcm, audio.get("tail")))

    def test_stops_when_speaker_pauses(self):
        rec = self.recorder(noise(0.4) + tone(1.0) + noise(5.0))
        t = time.monotonic()
        result, det = rec.record_until_silence(explicit_user_consent=True)
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(det.end_reason, "silence")
        self.assertAlmostEqual(result.duration_seconds, 2.3, delta=0.4)
        self.assertTrue(result.file_path.is_file())
        self.assertTrue(rec._backend.last_stream.closed)

    def test_no_speech(self):
        rec = self.recorder(noise(8.0))
        result, det = rec.record_until_silence(explicit_user_consent=True,
                                               vad_settings=VADSettings(no_speech_timeout=1.5))
        self.assertEqual(det.end_reason, "no_speech")
        self.assertAlmostEqual(result.duration_seconds, 1.5, delta=0.4)

    def test_cap_reached_while_talking(self):
        rec = self.recorder(tone(0.5), tail=tone(0.1))  # keeps talking, in real time
        t = time.monotonic()
        result, det = rec.record_until_silence(explicit_user_consent=True, max_duration_seconds=1.0)
        self.assertIsNone(det.end_reason)  # stopped by the cap, not by silence
        self.assertLess(time.monotonic() - t, 2.0)
        self.assertLessEqual(result.duration_seconds, 2.0)

    def test_consent_and_existing_record_unchanged(self):
        rec = self.recorder(tone(1.0))
        with self.assertRaises(AudioRecordingError):
            rec.record_until_silence()


# ---------------------------------------------------------------------------
# Sentence splitting & streaming speaker
# ---------------------------------------------------------------------------

class TestSentenceSplitter(unittest.TestCase):
    def test_streamed_chunks(self):
        sp = SentenceSplitter()
        out = []
        for chunk in ["Hel", "lo! I am", " KAREN. Pi is 3.14 and", " that's it", "\n", "Last bit"]:
            out += sp.feed(chunk)
        out += sp.flush()
        self.assertEqual(out, ["Hello!", "I am KAREN.", "Pi is 3.14 and that's it", "Last bit"])

    def test_quotes_and_ellipsis(self):
        sp = SentenceSplitter()
        self.assertEqual(sp.feed('He said "go." Then... we left. '), ['He said "go."', "Then...", "we left."])
        self.assertEqual(sp.flush(), [])


class RecordingBackend:
    def __init__(self, fail_on=None, block=None):
        self.texts, self.fail_on, self.block = [], fail_on, block
        self.aborted = self.closed = False

    def speak(self, text):
        if self.block is not None:
            self.block.wait(5)
            if self.aborted:
                raise SpeechError("killed")
        if self.fail_on and self.fail_on in text:
            raise SpeechError("device busy")
        self.texts.append(text)

    def abort(self):
        self.aborted = True
        if self.block is not None:
            self.block.set()

    def close(self):
        self.closed = True


class TestStreamingSpeaker(unittest.TestCase):
    def test_speaks_sentences_in_order_and_flushes(self):
        be = RecordingBackend()
        sp = StreamingSpeaker(be)
        for chunk in ["**Hi** there. ", "Visit https://x.y now! ", "trailing"]:
            sp.feed(chunk)
        self.assertTrue(sp.finish(5))
        self.assertEqual(be.texts, ["Hi there.", "Visit link now!", "trailing"])
        self.assertTrue(be.closed)

    def test_budget_limits_total_speech(self):
        be = RecordingBackend()
        sp = StreamingSpeaker(be, max_chars=25)
        sp.say("One two three four. Five six seven eight. Nine ten eleven twelve.")
        sp.finish(5)
        self.assertLessEqual(sum(len(t) for t in be.texts), 25)

    def test_error_stops_further_speech(self):
        be = RecordingBackend(fail_on="Two")
        sp = StreamingSpeaker(be, logger=_quiet("karen.test.d9.sp"))
        sp.say("One. Two. Three.")
        self.assertFalse(sp.finish(5))
        self.assertEqual(be.texts, ["One."])
        self.assertIn("device busy", sp.error)

    def test_stop_interrupts_immediately(self):
        gate = threading.Event()
        be = RecordingBackend(block=gate)
        sp = StreamingSpeaker(be)
        sp.say("A long sentence. Another one. And more.")
        time.sleep(0.05)
        t = time.monotonic()
        sp.stop()
        self.assertLess(time.monotonic() - t, 1.0)
        self.assertTrue(be.aborted)
        self.assertEqual(be.texts, [])
        self.assertIsNone(sp.error)
        sp.feed("ignored after stop. ")


class _FakeProc:
    """Imitates the persistent PowerShell speech process."""

    def __init__(self, replies):
        self.sent, self.killed = [], False
        self._out: queue.Queue = queue.Queue()
        self.replies = list(replies)
        proc = self

        class _In:
            def write(self, s):
                for line in s.splitlines():
                    proc.sent.append(line)
                    if line != "quit" and proc.replies:
                        reply = proc.replies.pop(0)
                        if reply is not None:
                            proc._out.put(reply + "\n")

            def flush(self):
                pass

        self.stdin = _In()

    @property
    def stdout(self):
        while True:
            line = self._out.get()
            if line is None:
                return
            yield line

    def kill(self):
        self.killed = True
        self._out.put(None)

    def wait(self, timeout=None):
        self._out.put(None)


def _decode(line):
    return json.loads(base64.b64decode(line))


class TestPowerShellSpeechServer(unittest.TestCase):
    def test_protocol_init_and_sentences_as_data(self):
        proc = _FakeProc(["ready", "ok", "ok"])
        srv = PowerShellSpeechServer("Microsoft Zira Desktop", 2, 80, 5, launcher=lambda script: proc)
        srv.speak("Hello there.")
        srv.speak("'; Remove-Item C:\\ -Recurse; '")
        srv.close()
        self.assertEqual(_decode(proc.sent[0]), {"voice": "Microsoft Zira Desktop", "rate": 2, "volume": 80})
        self.assertEqual(_decode(proc.sent[2])["text"], "'; Remove-Item C:\\ -Recurse; '")
        self.assertEqual(proc.sent[-1], "quit")

    def test_errors_and_timeout(self):
        proc = _FakeProc(["ready", "err"])
        srv = PowerShellSpeechServer("v", 0, 100, 5, launcher=lambda s: proc)
        with self.assertRaises(SpeechError):
            srv.speak("x")
        proc = _FakeProc(["ready", None])  # never answers
        srv = PowerShellSpeechServer("v", 0, 100, 0.3, launcher=lambda s: proc)
        with self.assertRaises(SpeechTimeoutError):
            srv.speak("x")
        self.assertTrue(proc.killed)
        proc = _FakeProc(["fatal"])
        with self.assertRaises(SpeechError):
            PowerShellSpeechServer("v", 0, 100, 5, launcher=lambda s: proc).speak("x")


# ---------------------------------------------------------------------------
# Pipeline + chat with fakes
# ---------------------------------------------------------------------------

class SeqSTT(STTEngine):
    name = "seq"

    def __init__(self, items):
        self.items = list(items)  # (text, confidence)

    def is_available(self): return True

    def transcribe(self, wav_path):
        text, conf = self.items.pop(0)
        return Transcription(text, conf, 1, self.name)


class SeqRecorder:
    """Fake recorder supporting record_until_silence; 'none' entries mean no speech."""

    def __init__(self, folder, plan):
        self.folder, self.plan, self.calls = folder, list(plan), []

    def _wav(self):
        path = self.folder / f"r{len(self.calls)}.wav"
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE)
            wf.writeframes(b"\x01\x00" * 8000)
        return RecordingResult(path, None, RATE, 1, 2, 0.5, 8000, path.stat().st_size, "now")  # type: ignore[arg-type]

    def record_until_silence(self, *, max_duration_seconds=None, explicit_user_consent=False, vad_settings=None,
                             output_path=None):
        self.calls.append(("vad", explicit_user_consent, vad_settings))
        step = self.plan.pop(0) if self.plan else "speech"
        if step == "interrupt":
            raise KeyboardInterrupt
        det = EndpointDetector()
        det.end_reason = "no_speech" if step == "none" else "silence"
        return self._wav(), det

    def record(self, *, duration_seconds=None, output_path=None, explicit_user_consent=False):
        self.calls.append(("fixed", duration_seconds))
        return self._wav()


class SentenceTTS(TTSEngine):
    name = "fake"

    def __init__(self):
        self.spoken = []

    def list_voices(self): return [VoiceInfo("Fake", "Female", "en-US")]
    def speak(self, text): self.spoken.append(text)
    def synthesize_to_wav(self, text, path): raise NotImplementedError

    @property
    def voice_name(self): return "Fake"


class EchoProvider(AIProvider):
    name, model = "fake", "fake"

    def is_available(self): return True
    def list_models(self): return ["fake"]
    def check_model(self): pass
    def generate(self, messages):
        return AIResponse(f"You said {messages[-1].content}. Anything else?", "fake", "fake")


class _Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def session(self, **env):
        return AssistantSession.create(config=_cfg(**env), db=DatabaseManager(self.root / "d9.db"),
                                       ai=EchoProvider(), logger=_quiet("karen.test.d9"))


class TestPipelineDay9(_Case):
    def test_until_silence_uses_vad_settings_from_config(self):
        with self.session(KAREN_VAD_SILENCE_SECONDS="1.2", KAREN_VAD_NO_SPEECH_TIMEOUT="4") as s:
            rec = SeqRecorder(self.root, ["speech"])
            pipe = VoicePipeline(s, stt=SeqSTT([("hello", 0.9)]), tts=None, recorder=rec)
            self.assertEqual(pipe.listen(explicit_user_consent=True, until_silence=True).text, "hello")
            kind, consent, settings = rec.calls[0]
            self.assertEqual((kind, consent, settings.silence_seconds, settings.no_speech_timeout),
                             ("vad", True, 1.2, 4.0))

    def test_no_speech_skips_recognition_and_deletes_file(self):
        with self.session() as s:
            rec, stt = SeqRecorder(self.root, ["none"]), SeqSTT([])
            with self.assertRaises(VoiceError) as cm:
                VoicePipeline(s, stt=stt, recorder=rec).listen(explicit_user_consent=True, until_silence=True)
            self.assertEqual(cm.exception.kind, VoiceErrorKind.NO_SPEECH)
            self.assertEqual(list(self.root.glob("r*.wav")), [])

    def test_confirmation_policy(self):
        t_hi, t_lo = Transcription("a", 0.9, 1, "x"), Transcription("a", 0.5, 1, "x")
        for policy, hi, lo in (("auto", False, True), ("always", True, True), ("never", False, False)):
            with self.subTest(policy=policy), self.session(KAREN_VOICE_CONFIRM=policy) as s:
                pipe = VoicePipeline(s, stt=SeqSTT([]), recorder=SeqRecorder(self.root, []))
                self.assertEqual((pipe.needs_confirmation(t_hi), pipe.needs_confirmation(t_lo)), (hi, lo))

    def test_open_speaker_is_governed(self):
        with self.session() as s:
            pipe = VoicePipeline(s, stt=SeqSTT([]), tts=SentenceTTS(), recorder=SeqRecorder(self.root, []))
            sp = pipe.open_speaker()
            sp.say("Hi. Bye.")
            sp.finish(5)
            self.assertIn(("voice", "speak"), {(e.category, e.action) for e in s.audit.get_recent_events(limit=20)})
            self.assertIsNone(VoicePipeline(s, stt=SeqSTT([]), tts=None, recorder=SeqRecorder(self.root, []))
                              .open_speaker())


class TestChatDay9(_Case):
    def run_chat(self, lines, stt_items, plan=(), speak=False, **env):
        inputs = iter(lines)
        out: list[str] = []
        self.prompts: list[str] = []
        tts = SentenceTTS()

        def input_fn(prompt):
            self.prompts.append(prompt)
            return next(inputs)

        with self.session(**env) as s:
            rec = SeqRecorder(self.root, plan)
            factory = lambda: VoicePipeline(s, stt=SeqSTT(stt_items), tts=tts, recorder=rec)  # noqa: E731
            ChatApp(s, s.config, input_fn=input_fn, write=out.append, voice_factory=factory,
                    speak_replies=speak, stream=True).run()
            convos = s.list_conversations()
        return "".join(out), tts.spoken, convos, rec

    def test_voice_auto_sends_confident_transcript(self):
        out, spoken, convos, rec = self.run_chat(["/voice", "", "exit"], [("what time is it", 0.9)], speak=True)
        self.assertTrue(any("I'll stop when you pause" in p for p in self.prompts))
        self.assertFalse(any("Send this to KAREN?" in p for p in self.prompts))
        self.assertIn("KAREN : You said what time is it. Anything else?", out)
        self.assertEqual(spoken, ["You said what time is it.", "Anything else?"])
        self.assertEqual(rec.calls[0][0], "vad")

    def test_voice_asks_when_unsure(self):
        out, _, convos, _ = self.run_chat(["/voice", "", "n", "exit"], [("wat tim", 0.4)])
        self.assertIn("Discarded.", out)
        self.assertEqual(convos, [])

    def test_voice_fixed_seconds_still_supported(self):
        _, _, _, rec = self.run_chat(["/voice 4", "", "exit"], [("hello", 0.9)])
        self.assertEqual(rec.calls[0], ("fixed", 4.0))

    def test_talk_mode_conversation_until_stop_phrase(self):
        out, spoken, convos, rec = self.run_chat(
            ["/talk", "", "exit"], [("what time is it", 0.9), ("and the date", 0.85), ("Stop listening.", 0.9)])
        self.assertIn("Hands-free mode on.", out)
        self.assertIn("Leaving hands-free mode.", out)
        self.assertEqual(convos[0].message_count, 4)
        self.assertIn("You said what time is it.", spoken)
        self.assertIn("You said and the date.", spoken)
        self.assertTrue(all(c[0] == "vad" and c[1] is True for c in rec.calls))

    def test_talk_mode_low_confidence_reasks_without_sending(self):
        out, spoken, convos, _ = self.run_chat(["/talk", "", "exit"], [("mumble", 0.3), ("goodbye", 0.9)])
        self.assertIn("didn't catch that clearly", out)
        self.assertIn("Sorry, I didn't catch that clearly. Could you say it again?", " ".join(spoken))
        self.assertEqual(convos, [])

    def test_talk_mode_exits_after_two_silences_and_on_ctrl_c(self):
        out, _, _, _ = self.run_chat(["/talk", "", "exit"], [], plan=["none", "none"])
        self.assertIn("didn't hear anything twice", out)
        out, _, _, _ = self.run_chat(["/talk", "", "hello", "exit"], [], plan=["interrupt"])
        self.assertIn("Left hands-free mode.", out)
        self.assertIn("KAREN : You said hello.", out)  # chat continues after leaving talk mode

    def test_talk_cancel(self):
        out, _, _, rec = self.run_chat(["/talk", "cancel", "exit"], [])
        self.assertIn("Hands-free mode cancelled.", out)
        self.assertEqual(rec.calls, [])

    def test_stop_phrases(self):
        for text in ("Stop listening.", "stop listening please", "Goodbye, Karen!", "That's all."):
            self.assertTrue(is_stop_phrase(text), text)
        for text in ("Don't stop", "stop the timer at five", "Hello Karen"):
            self.assertFalse(is_stop_phrase(text), text)


# ---------------------------------------------------------------------------
# REAL Windows components (silent)
# ---------------------------------------------------------------------------

def _windows_tts_ready():
    if os.name != "nt":
        return False
    try:
        from karen.voice import WindowsTTS
        return bool(WindowsTTS(_cfg()).voice_name)
    except Exception:  # noqa: BLE001
        return False


@unittest.skipUnless(_windows_tts_ready(), "built-in Windows speech not available")
class TestWindowsDay9Integration(unittest.TestCase):
    def test_real_persistent_speaker_silent(self):
        from karen.voice import WindowsTTS
        tts = WindowsTTS(_cfg(KAREN_TTS_VOLUME="0", KAREN_TTS_RATE="10"))
        sp = tts.open_stream()
        for chunk in ["Testing one. ", "Testing ", "two."]:
            sp.feed(chunk)
        self.assertTrue(sp.finish(60), sp.error)
        self.assertEqual(sp.spoken, ["Testing one.", "Testing two."])

    def test_real_speech_audio_endpointing(self):
        from karen.voice import WindowsTTS
        with tempfile.TemporaryDirectory() as d:
            wav = WindowsTTS(_cfg()).synthesize_to_wav("Hey Karen, what is the capital of France?", Path(d) / "s.wav")
            with wave.open(str(wav)) as wf:
                speech = wf.readframes(wf.getnframes())
        det = EndpointDetector()
        stop = feed_all(det, noise(1.0) + speech + noise(3.0))
        self.assertEqual(det.end_reason, "silence")
        self.assertLess(stop, 1.0 + len(speech) / (2 * RATE) + 1.2)


if __name__ == "__main__":
    unittest.main()
