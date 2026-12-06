"""Whisper speech-to-text tests (Day 8 follow-up).

Unit tests inject a fake model. ``TestWhisperIntegration`` uses the REAL local
model in models/whisper/base.en (and Windows TTS to produce speech) and is
skipped automatically when either is unavailable. No network access is used.
"""

from __future__ import annotations

import os
import tempfile
import unittest
import wave
from dataclasses import dataclass
from pathlib import Path

from karen.config import load_config
from karen.voice import (
    NoSpeechDetectedError,
    SpeechError,
    SpeechUnavailableError,
    WhisperSTT,
    WindowsSTT,
    WindowsTTS,
    create_stt_engine,
    whisper_model_present,
)
from karen.voice.whisper_stt import whisper_package_available

PROJECT_MODEL = Path(__file__).resolve().parent.parent / "models" / "whisper" / "base.en"


def _cfg(**env):
    return load_config(env_file="definitely-missing.env", environ=env)


def _wav(path: Path, seconds: float = 0.5) -> Path:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * int(16000 * seconds))
    return path


@dataclass
class Seg:
    text: str
    avg_logprob: float
    no_speech_prob: float = 0.0


class FakeModel:
    def __init__(self, segments=None, fail=None):
        self.segments, self.fail, self.calls = segments or [], fail, []

    def transcribe(self, path, **kw):
        self.calls.append((path, kw))
        if self.fail:
            raise self.fail
        return iter(self.segments), {"language": "en"}


class _Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.model_dir = self.root / "model"
        self.model_dir.mkdir()
        (self.model_dir / "model.bin").write_bytes(b"x")
        (self.model_dir / "config.json").write_text("{}")
        self.wav = _wav(self.root / "a.wav")

    def tearDown(self):
        self._tmp.cleanup()

    def engine(self, model, **env):
        loads = []

        def factory(path):
            loads.append(path)
            return model
        eng = WhisperSTT(_cfg(KAREN_WHISPER_MODEL_DIR=str(self.model_dir), **env), model_factory=factory)
        eng.loads = loads  # type: ignore[attr-defined]
        return eng


class TestWhisperSTT(_Case):
    def test_transcription_text_confidence_and_options(self):
        model = FakeModel([Seg(" Hello, Karen.", -0.1), Seg(" How are you? ", -0.3)])
        eng = self.engine(model, KAREN_WHISPER_BEAM_SIZE="3")
        t = eng.transcribe(self.wav)
        self.assertEqual(t.text, "Hello, Karen. How are you?")
        self.assertEqual((t.segments, t.engine), (2, "whisper"))
        self.assertAlmostEqual(t.confidence, 0.823, places=2)
        kw = model.calls[0][1]
        self.assertEqual((kw["language"], kw["beam_size"], kw["vad_filter"]), ("en", 3, True))

    def test_model_loaded_once(self):
        eng = self.engine(FakeModel([Seg("hi", -0.2)]))
        eng.transcribe(self.wav)
        eng.model_dir  # noqa: B018
        eng._model.segments = [Seg("again", -0.2)]
        eng.transcribe(self.wav)
        self.assertEqual(len(eng.loads), 1)

    def test_no_speech(self):
        with self.assertRaises(NoSpeechDetectedError):
            self.engine(FakeModel([])).transcribe(self.wav)
        with self.assertRaises(NoSpeechDetectedError):
            self.engine(FakeModel([Seg("you", -1.0, no_speech_prob=0.95)])).transcribe(self.wav)

    def test_errors(self):
        with self.assertRaises(SpeechError):
            self.engine(FakeModel(fail=RuntimeError("bad"))).transcribe(self.wav)
        bad = self.root / "bad.wav"
        bad.write_bytes(b"no")
        model = FakeModel([Seg("x", -0.1)])
        with self.assertRaises(SpeechError):
            self.engine(model).transcribe(bad)
        self.assertEqual(model.calls, [])

    def test_missing_model_dir(self):
        eng = WhisperSTT(_cfg(KAREN_WHISPER_MODEL_DIR=str(self.root / "nope")), model_factory=lambda p: FakeModel())
        self.assertFalse(eng.is_available())
        with self.assertRaises(SpeechUnavailableError):
            eng.transcribe(self.wav)
        self.assertTrue(whisper_model_present(self.model_dir))
        self.assertFalse(whisper_model_present(self.root))


class TestEngineSelection(_Case):
    def test_explicit_windows(self):
        self.assertIsInstance(create_stt_engine(_cfg(KAREN_STT_ENGINE="windows")), WindowsSTT)

    def test_explicit_whisper_even_if_missing(self):
        eng = create_stt_engine(_cfg(KAREN_STT_ENGINE="whisper", KAREN_WHISPER_MODEL_DIR=str(self.root / "x")))
        self.assertIsInstance(eng, WhisperSTT)

    def test_auto_falls_back_to_windows_without_model(self):
        eng = create_stt_engine(_cfg(KAREN_WHISPER_MODEL_DIR=str(self.root / "missing")))
        self.assertIsInstance(eng, WindowsSTT)

    @unittest.skipUnless(whisper_package_available(), "faster-whisper not installed")
    def test_auto_prefers_whisper_when_model_present(self):
        self.assertIsInstance(create_stt_engine(_cfg(KAREN_WHISPER_MODEL_DIR=str(self.model_dir))), WhisperSTT)

    def test_config_validation(self):
        for bad in ({"KAREN_STT_ENGINE": "cloud"}, {"KAREN_WHISPER_COMPUTE_TYPE": "float99"},
                    {"KAREN_WHISPER_BEAM_SIZE": "0"}, {"KAREN_WHISPER_MODEL_DIR": "."}):
            with self.assertRaises(ValueError, msg=bad):
                _cfg(**bad)


def _integration_ready() -> bool:
    if os.name != "nt" or not whisper_package_available() or not whisper_model_present(PROJECT_MODEL):
        return False
    try:
        return bool(WindowsTTS(_cfg()).voice_name)
    except Exception:  # noqa: BLE001
        return False


@unittest.skipUnless(_integration_ready(), "Whisper model/package or Windows TTS not available")
class TestWhisperIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = _cfg(KAREN_WHISPER_MODEL_DIR=str(PROJECT_MODEL))
        cls.engine = WhisperSTT(cls.cfg)

    def test_real_model_transcribes_spoken_name_correctly(self):
        with tempfile.TemporaryDirectory() as d:
            wav = WindowsTTS(self.cfg).synthesize_to_wav("Hey Karen, what did I just ask you about?",
                                                         Path(d) / "q.wav")
            t = self.engine.transcribe(wav)
        self.assertIn("karen", t.text.lower())
        self.assertIn("what did i just ask you", t.text.lower())
        self.assertGreater(t.confidence, 0.5)

    def test_real_model_silence(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(NoSpeechDetectedError):
                self.engine.transcribe(_wav(Path(d) / "s.wav", 1.5))


if __name__ == "__main__":
    unittest.main()
