"""Day 8 MANUAL voice verification (not collected by pytest).

Default mode (no microphone, nothing played aloud):
    .\\.venv\\Scripts\\python.exe tests\\manual_day8_voice_test.py
  The question is spoken by the built-in female voice into a WAV file which
  stands in for the microphone; then REAL speech recognition -> REAL local
  model -> REAL text-to-speech (written to a WAV file) are verified.

Live mode (uses YOUR microphone and speakers, push-to-talk with consent):
    .\\.venv\\Scripts\\python.exe tests\\manual_day8_voice_test.py --live
  Speak when prompted; KAREN answers aloud.

Uses an isolated temporary database in both modes.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from karen.ai import AIError, OllamaProvider  # noqa: E402
from karen.config import load_config  # noqa: E402
from karen.memory import DatabaseManager  # noqa: E402
from karen.session import AssistantSession  # noqa: E402
from karen.voice import WindowsTTS, create_stt_engine, validate_wav_file  # noqa: E402
from karen.voice.pipeline import VoiceError, VoicePipeline  # noqa: E402
from karen.voice.recorder import RecordingResult  # noqa: E402


class SpokenQuestionRecorder:
    """Stands in for the microphone: 'records' a question spoken by Windows TTS."""

    def __init__(self, tts: WindowsTTS, folder: Path, questions: list[str]):
        self.tts, self.folder, self.questions = tts, folder, list(questions)

    def record(self, *, duration_seconds=None, output_path=None, explicit_user_consent=False):
        assert explicit_user_consent, "pipeline must pass explicit consent"
        path = self.tts.synthesize_to_wav(self.questions.pop(0), self.folder / f"q{len(self.questions)}.wav")
        info = validate_wav_file(path)
        return RecordingResult(path, None, info["sample_rate"], info["channels"], 2,  # type: ignore[arg-type]
                               info["duration_seconds"], info["frame_count"], info["file_size_bytes"], "now")


def check(label: str, ok: bool, results: list[bool]) -> None:
    results.append(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")


def simulated(config) -> int:
    results: list[bool] = []
    tts = WindowsTTS(config)
    stt = create_stt_engine(config)
    print(f"Voice: {tts.voice_name} | STT: {stt.name} | Model: {config.local_model.model}\n")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        questions = ["Hello Karen. Can you tell me a fun fact about computers?",
                     "What did I just ask you about?"]
        recorder = SpokenQuestionRecorder(tts, folder, questions)
        with AssistantSession.create(config, db=DatabaseManager(folder / "voice.db"),
                                     ai=OllamaProvider(config.local_model)) as s:
            pipe = VoicePipeline(s, stt=stt, tts=tts, recorder=recorder)
            cid = None
            transcripts = []
            for i, spoken in enumerate(questions, 1):
                t0 = time.monotonic()
                heard = pipe.listen(explicit_user_consent=True)
                t1 = time.monotonic()
                ctx = s.process_message(heard.text, conversation_id=cid)
                t2 = time.monotonic()
                reply_wav = tts.synthesize_to_wav(ctx.ai_response, folder / f"reply{i}.wav")
                t3 = time.monotonic()
                cid = ctx.conversation_id
                transcripts.append(heard.text)
                info = validate_wav_file(reply_wav, expected_sample_rate=16000, expected_channels=1)
                print(f"SPOKEN : {spoken}")
                print(f"HEARD  : {heard.text}   (confidence {heard.confidence:.2f}, STT {t1 - t0:.1f}s)")
                print(f"KAREN  : {ctx.ai_response}   (LLM {t2 - t1:.1f}s)")
                print(f"SPEECH : reply synthesized, {info['duration_seconds']:.1f}s of audio (TTS {t3 - t2:.1f}s)\n")
                check(f"turn {i}: speech recognized", bool(heard.text), results)
                check(f"turn {i}: reply audio is valid 16 kHz mono WAV", info["duration_seconds"] > 0.5, results)
            check("turn 1 transcript contains key words 'fact' and 'computer'",
                  "fact" in transcripts[0].lower() and "computer" in transcripts[0].lower(), results)
            hist = s.memory.get_conversation_history(cid)
            check("4 messages stored in one conversation", len(hist) == 4, results)
            check("stored user turns are the transcripts", [m.content for m in hist if m.role == "user"] == transcripts,
                  results)
            check("turn 2 answer uses context (mentions computers)", "computer" in hist[-1].content.lower(), results)
            leftovers = [p for p in folder.glob("q*.wav")]
            check("temporary recordings deleted after transcription", leftovers == [], results)
    print(f"Day 8 voice verification: {sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


def live(config) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        with AssistantSession.create(config, db=DatabaseManager(Path(tmp) / "live.db"),
                                     ai=OllamaProvider(config.local_model)) as s:
            pipe = VoicePipeline(s, stt=create_stt_engine(config), tts=WindowsTTS(config))
            print(f"Voice: {pipe.tts.voice_name}. Each turn records {config.audio.default_duration_seconds:g}s.")
            cid = None
            while True:
                if input("\nPress Enter to speak (or type q to quit): ").strip().lower() == "q":
                    return 0
                print("Listening...")
                try:
                    result = pipe.run_turn(conversation_id=cid, explicit_user_consent=True)
                except VoiceError as exc:
                    print(f"[!] {exc}")
                    continue
                cid = result.response.conversation_id
                print(f"HEARD : {result.transcription.text} ({result.transcription.confidence:.2f})")
                print(f"KAREN : {result.response.ai_response}")
                if result.speak_error:
                    print(f"[!] {result.speak_error}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="use the real microphone and speakers")
    args = ap.parse_args()
    config = load_config(env_file=ROOT / ".env")
    try:
        OllamaProvider(config.local_model).check_model()
    except AIError as exc:
        print(f"[BLOCKED] {exc}")
        return 2
    return live(config) if args.live else simulated(config)


if __name__ == "__main__":
    sys.exit(main())
