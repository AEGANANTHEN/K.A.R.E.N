"""MANUAL: compare installed Whisper models on synthetic but realistic speech.

    .\\.venv\\Scripts\\python.exe tests\\manual_stt_benchmark.py

Uses the built-in Windows voices (male + female, slow/fast), adds room noise and
a very quiet "far from the mic" variant, then reports word error rate (WER) and
time per utterance for every installed model. Nothing is recorded or uploaded.
"""

from __future__ import annotations

import random
import re
import sys
import tempfile
import time
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from karen.config import load_config  # noqa: E402
from karen.voice import WhisperSTT, WindowsTTS  # noqa: E402

PHRASES = [
    "Hey Karen, open Notepad.",
    "Remind me to submit my digital forensics assignment on Friday at five.",
    "Search the web for the best budget laptops in India.",
    "Take a note that the cryptography exam starts at nine thirty.",
    "Is this link safe to open?",
    "What did I ask you about yesterday's network security lecture?",
    "Organize my downloads folder and then lock my computer.",
    "Summarize the PDF about incident response procedures.",
]
CONDITIONS = [("David", 0, 1.0, 0), ("Zira", 3, 1.0, 0), ("David", -2, 1.0, 300), ("Zira", 0, 0.12, 120)]


def words(t):
    return re.sub(r"[^a-z0-9' ]", " ", t.lower().replace("karen", "karen")).split()


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / max(1, len(r))


def degrade(src: Path, dst: Path, gain: float, noise: int) -> None:
    random.seed(1)
    with wave.open(str(src)) as wf:
        pcm = array("h", wf.readframes(wf.getnframes()))
    pad = array("h", [0] * 8000)
    out = array("h", (max(-32768, min(32767, int(s * gain) + random.randint(-noise, noise)))
                      for s in pad + pcm + pad))
    with wave.open(str(dst), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000); wf.writeframes(out.tobytes())


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    samples = []
    for voice, rate, gain, noise in CONDITIONS:
        tts = WindowsTTS(load_config(environ={"KAREN_TTS_VOICE": f"Microsoft {voice} Desktop", "KAREN_TTS_RATE": str(rate)}))
        for i, text in enumerate(PHRASES):
            clean = tts.synthesize_to_wav(text, tmp / f"{voice}{rate}_{i}.wav")
            noisy = tmp / f"{voice}{rate}_{gain}_{noise}_{i}_n.wav"
            degrade(clean, noisy, gain, noise)
            samples.append((f"{voice} rate {rate:+d} gain {gain} noise {noise}", text, noisy))
    results = {}
    for model in ("base.en", "small.en"):
        d = ROOT / "models" / "whisper" / model
        if not (d / "model.bin").is_file():
            print(f"{model}: not installed")
            continue
        stt = WhisperSTT(load_config(environ={"KAREN_WHISPER_MODEL_DIR": str(d)}))
        stt.preload()
        errs, times, per_cond = [], [], {}
        for cond, text, path in samples:
            t0 = time.monotonic()
            try:
                hyp = stt.transcribe(path).text
            except Exception as exc:  # noqa: BLE001
                hyp = f"<{type(exc).__name__}>"
            times.append(time.monotonic() - t0)
            e = wer(text, hyp)
            errs.append(e)
            per_cond.setdefault(cond, []).append(e)
            if e > 0:
                print(f"  [{model}] {cond}: {text!r} -> {hyp!r}")
        results[model] = (sum(errs) / len(errs), sum(times) / len(times), per_cond)
    print("\nModel      WER     avg s/utterance   exact")
    for model, (w, t, per) in results.items():
        print(f"{model:9} {w * 100:5.1f}%   {t:6.2f}")
        for cond, es in per.items():
            print(f"    {cond:38} WER {sum(es) / len(es) * 100:5.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
