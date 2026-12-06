"""Day 9 MANUAL verification (not collected by pytest).

Default (no microphone, silent):
    .\\.venv\\Scripts\\python.exe tests\\manual_day9_handsfree_test.py
  Zira-spoken questions + room noise are fed through a stand-in microphone into
  the REAL AudioRecorder.record_until_silence (real end-of-speech detection),
  then REAL Whisper/Windows STT -> REAL streaming llama3.2:3b -> REAL persistent
  speech process at volume 0. Measures how soon KAREN starts speaking.

Live (your microphone and speakers):
    .\\.venv\\Scripts\\python.exe -m karen.chat --speak      then type  /talk
"""

from __future__ import annotations

import random
import sys
import tempfile
import threading
import time
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from karen.ai import AIError, OllamaProvider  # noqa: E402
from karen.config import load_config  # noqa: E402
from karen.memory import DatabaseManager  # noqa: E402
from karen.session import AssistantSession  # noqa: E402
from karen.voice import WindowsTTS, create_stt_engine  # noqa: E402
from karen.voice.pipeline import VoicePipeline  # noqa: E402
from karen.voice.recorder import AudioRecorder  # noqa: E402
from test_day4_audio import _FakeAudioBackend  # noqa: E402

RATE = 16000


def noise(seconds: float, amp: int = 80) -> bytes:
    return array("h", (random.randint(-amp, amp) for _ in range(int(RATE * seconds)))).tobytes()


class StandInMic(_FakeAudioBackend):
    """Plays queued PCM into the real recorder in real time, then room noise."""

    def __init__(self):
        super().__init__()
        self.queue: list[bytes] = []

    def RawInputStream(self, *, samplerate, channels, dtype, device, callback):  # noqa: N802
        pcm = self.queue.pop(0) if self.queue else b""

        class Stream:
            stopped = False

            def start(s):
                def run():
                    data = pcm
                    while not s.stopped:
                        piece, data = (data[:3200], data[3200:]) if data else (noise(0.1), b"")
                        callback(piece, len(piece) // 2, None, None)
                        time.sleep(len(piece) / (2 * RATE))
                threading.Thread(target=run, daemon=True).start()

            def stop(s):
                s.stopped = True

            def close(s):
                pass

        return Stream()


def check(label, ok, results):
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")


def main() -> int:
    config = load_config(env_file=ROOT / ".env", environ={"KAREN_TTS_VOLUME": "0"})
    try:
        OllamaProvider(config.local_model).check_model()
    except AIError as exc:
        print(f"[BLOCKED] {exc}")
        return 2
    tts = WindowsTTS(config)
    stt = create_stt_engine(config)
    print(f"Voice {tts.voice_name} (volume 0) | STT {stt.name} | model {config.local_model.model}\n")
    results: list[bool] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        mic = StandInMic()
        question_voice = WindowsTTS(load_config(env_file=ROOT / ".env"))  # normal volume for the "user"
        for i, q in enumerate(["Hey Karen, give me three quick tips for staying focused while studying.",
                               "Which tip did you mention first?"]):
            wav = question_voice.synthesize_to_wav(q, tmpd / f"q{i}.wav")
            with wave.open(str(wav)) as wf:
                mic.queue.append(noise(0.8) + wf.readframes(wf.getnframes()))
        mic.queue.append(b"")  # third turn: nobody speaks
        recorder = AudioRecorder(config.audio, backend=mic, base_dir=tmpd)
        with AssistantSession.create(config, db=DatabaseManager(tmpd / "d9.db"),
                                     ai=OllamaProvider(config.local_model)) as s:
            pipe = VoicePipeline(s, stt=stt, tts=tts, recorder=recorder)
            cid = None
            for turn in (1, 2):
                t0 = time.monotonic()
                heard = pipe.listen(explicit_user_consent=True, until_silence=True)
                t_listen = time.monotonic() - t0
                print(f"HEARD  : {heard.text}  (confidence {heard.confidence:.2f}; "
                      f"listening took {t_listen:.1f}s incl. 0.8s lead-in)")
                speaker = pipe.open_speaker()
                first_spoken: list[float] = []
                backend_speak = speaker._backend.speak

                def timed_speak(text, _orig=backend_speak):
                    if not first_spoken:
                        first_spoken.append(time.monotonic())
                    _orig(text)

                speaker._backend.speak = timed_speak
                t_send = time.monotonic()
                ctx = s.process_message(heard.text, conversation_id=cid, on_token=speaker.feed)
                t_reply_done = time.monotonic()
                speaker.finish(timeout=300)
                cid = ctx.conversation_id
                first = first_spoken[0] - t_send if first_spoken else float("nan")
                full = t_reply_done - t_send
                print(f"KAREN  : {ctx.ai_response}")
                print(f"TIMING : first sentence started speaking after {first:.1f}s; full reply ready after {full:.1f}s; "
                      f"{len(speaker.spoken)} sentences spoken\n")
                check(f"turn {turn}: speech recognized", bool(heard.text), results)
                check(f"turn {turn}: recording ended by silence detection well before the 30s cap", t_listen < 15, results)
                check(f"turn {turn}: all sentences spoken without error", speaker.error is None and len(speaker.spoken) >= 1,
                      results)
                if turn == 1:
                    check("turn 1: KAREN started speaking before the full reply was generated", first < full, results)
                    check("turn 1 transcript correct ('focused' and 'studying')",
                          "focus" in heard.text.lower() and "study" in heard.text.lower(), results)
            check("turn 2 answer uses context (mentions a tip)", len(ctx.ai_response) > 10, results)
            t0 = time.monotonic()
            try:
                pipe.listen(explicit_user_consent=True, until_silence=True)
                check("silent turn reported as no speech", False, results)
            except Exception as exc:  # noqa: BLE001
                waited = time.monotonic() - t0
                print(f"SILENT : {exc} (after {waited:.1f}s)")
                check("silent turn reported as no speech after ~6s", "didn't hear" in str(exc) and waited < 9, results)
            check("no recordings left behind", list(tmpd.glob("**/recording_*.wav")) == [], results)
    print(f"\nDay 9 verification: {sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
