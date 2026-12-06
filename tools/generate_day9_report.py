"""Generate docs/KAREN_Day9_Final_Audit_Report.pdf (stdlib only).

Figures copied from real runs on 2026-12-05 (Windows 11, Python 3.11.5, .venv,
Ollama llama3.2:3b, Whisper base.en, Microsoft Zira).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_pdf import build_pdf  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "docs" / "KAREN_Day9_Final_Audit_Report.pdf"

CONTENT: list[tuple[str, str]] = [
    ("title", "KAREN - Day 9 Final Audit Report"),
    ("p", "Hands-Free Conversation: stop-on-pause recording, sentence-by-sentence speech, auto-send, /talk mode"),
    ("p", "Date: 2026-12-05 | Windows 11, Python 3.11.5 (.venv) | llama3.2:3b | Whisper base.en | Microsoft Zira"),
    ("p", "Overall status: COMPLETE (live microphone test of the new modes pending with the user)"),

    ("h1", "1. Executive summary"),
    ("p", "Day 9 removes the friction found in the user's live Day 8 test. Recording now ends automatically when the "
          "user stops talking; KAREN starts speaking after the first sentence while the rest of the answer is still being "
          "generated; confident transcripts are sent without an extra key press; and /talk provides a hands-free "
          "listen-answer-listen loop. 246 automated tests pass (211 earlier + 35 new) and a real-component run passed "
          "11/11, with speech starting 8.3 s before the full reply was ready on a long answer."),

    ("h1", "2. Objectives (from the user's Day 8 feedback + roadmap; no separate spec supplied)"),
    ("b", "A. Stop recording when the user stops talking - DONE (EndpointDetector + record_until_silence)"),
    ("b", "B. Speak sooner - DONE (StreamingSpeaker + persistent PowerShellSpeechServer)"),
    ("b", "C. Fewer key presses - DONE (KAREN_VOICE_CONFIRM=auto, threshold 0.75)"),
    ("b", "D. Hands-free conversation - DONE (/talk)"),
    ("b", "'Hey KAREN' wake word - deferred to Day 10"),

    ("h1", "3. Architecture changes"),
    ("code", "/talk -> consent once -> loop:\n"
             "  AudioRecorder.record_until_silence (EndpointDetector in audio callback)   [voice.record_audio]\n"
             "  -> Whisper transcribe (no_speech turns skip STT)                          [voice.transcribe]\n"
             "  -> stop phrase? leave | confidence < 0.75? spoken re-ask, nothing sent\n"
             "  -> AssistantSession.process_message(on_token=print + speaker.feed)        [memory.*, ai.generate]\n"
             "  -> StreamingSpeaker -> PowerShellSpeechServer (one process per reply)     [voice.speak]\n"
             "  -> listen again only after speech finished (half-duplex)"),
    ("b", "vad.py: 30 ms RMS frames, noise-floor calibration (20th percentile, capped at 500), threshold x3 clamped 250-2500, 0.15 s to start, 0.9 s silence to end, 6 s no-speech timeout."),
    ("b", "Recorder: optional endpoint fed from the audio callback; stream is never stopped inside its own callback."),
    ("b", "speaker.py: sentence splitter, ordered worker, total character budget, instant stop(); server protocol = base64 JSON lines with ready/ok/err acknowledgements."),
    ("b", "Pipeline: listen(until_silence=), needs_confirmation(), open_speaker(); chat: /voice stop-on-pause, /talk, Ctrl+C interrupts speech."),

    ("h1", "4. Files created"),
    ("b", "src/karen/voice/vad.py, src/karen/voice/speaker.py"),
    ("b", "tests/test_day9_handsfree.py (35 tests), tests/manual_day9_handsfree_test.py"),
    ("b", "tools/generate_day9_report.py, docs/KAREN_Day9_Final_Audit_Report.pdf"),

    ("h1", "5. Files modified"),
    ("b", "src/karen/voice/recorder.py (record_until_silence, endpoint), _powershell.py (start_powershell, encode_line), tts.py (open_stream), pipeline.py"),
    ("b", "src/karen/chat.py (/voice, /talk, streaming speech, announce, is_stop_phrase), src/karen/config.py (4 settings)"),
    ("b", "tests/test_day8_voice.py: chat test class pins KAREN_VOICE_CONFIRM=always (default changed to auto)"),
    ("b", ".env.example, README.md, docs/ARCHITECTURE.md, docs/DAILY_PROGRESS.md, docs/DEVELOPMENT_ROADMAP.md"),

    ("h1", "6. Dependencies"),
    ("p", "None added on Day 9 (standard library only). Uses the Day 8 follow-up faster-whisper install."),

    ("h1", "7. Automated test results (Day 9)"),
    ("p", "tests/test_day9_handsfree.py: 35 passed (+3 subtests), 0 failed, 0 skipped."),
    ("b", "Detector (9): RMS, end after silence, immediate speech, pause between words, no-speech timeout, short click ignored, noisy room, odd chunk sizes, settings validation"),
    ("b", "Recorder with a scripted microphone (4): stops on pause, no speech, cap while talking, consent"),
    ("b", "Sentence splitter (2), streaming speaker (4: order/flush/sanitize, budget, error stop, instant interrupt), speech server protocol incl. injection string, err, timeout+kill, fatal (2)"),
    ("b", "Pipeline (4): VAD settings from config, no-speech skips STT and deletes file, confirm policies, governed speaker"),
    ("b", "Chat (8): auto-send + spoken sentences, ask when unsure, fixed seconds, /talk until stop phrase, low-confidence re-ask, two silences + Ctrl+C, cancel, stop phrases"),
    ("b", "REAL Windows (2): persistent synthesizer at volume 0 speaks streamed sentences; detector ends a real Zira utterance correctly"),

    ("h1", "8. Regression test results"),
    ("code", "Day 1-5: 85   Day 6: 44   Day 7: 35   Day 8: 35 + Whisper 12   Day 9: 35\n"
             "TOTAL pytest      246 passed, 0 failed, 0 skipped (+17 subtests)\n"
             "unittest discover Ran 246 tests: OK\n"
             "compileall OK; import check 37/37 modules"),

    ("h1", "9. Manual verification (real components)"),
    ("p", "tests/manual_day9_handsfree_test.py: Zira-spoken questions with room noise fed through a stand-in microphone "
          "into the REAL AudioRecorder + detector, then Whisper, streaming llama3.2:3b and the persistent Zira process at volume 0."),
    ("code", "HEARD : Hey Karen, give me three quick tips for staying focused while studying.  (0.69)\n"
             "KAREN : Here are three quick tips ... Pomodoro Technique ... eliminate distractions ... music ...\n"
             "TIMING: first sentence spoken after 14.3 s; full reply ready after 22.6 s (cold model); 6 sentences\n"
             "HEARD : Which tip did you mention first?  (0.85)\n"
             "KAREN : The Pomodoro Technique was the first tip I mentioned. ...\n"
             "TIMING: first sentence spoken after 3.4 s; full reply ready after 5.0 s\n"
             "SILENT: I didn't hear anything. Please try again. (after 6.1 s)"),
    ("p", "Result 11/11 PASS. Day 8 hardware test (user, earlier today): mic + Whisper + spoken replies heard aloud - confirmed. "
          "The new /voice stop-on-pause and /talk modes have not yet been tried by the user on the real microphone."),

    ("h1", "10. Security and privacy audit"),
    ("b", "Microphone still requires explicit consent: Enter for /voice; one explicit start prompt for /talk, with clear 'listening' markers and three ways to stop."),
    ("b", "Half-duplex: the microphone is never open while KAREN speaks, and no background listening exists outside /talk."),
    ("b", "Low-confidence speech in /talk is never sent; KAREN asks to repeat."),
    ("b", "Speech server script is a constant; sentences travel only as base64 data lines (tested with an injection string)."),
    ("b", "Recordings deleted after each turn (also no-speech turns); audit holds counts/confidence only."),
    ("b", "Model output is still only displayed/spoken, never executed."),

    ("h1", "11. Problems encountered and fixes"),
    ("b", "Steady speech from the first instant inflated the noise calibration so speech was never detected -> noise floor capped at RMS 500 (found by unit test)."),
    ("b", "Killing the speech process during stop() logged a false error -> intentional interrupts are not errors."),
    ("b", "Test/verification harness issues (fake mic faster than real time; volume-0 voice also muted the test questions) -> fixed in the harness, not the product."),

    ("h1", "12. Remaining limitations"),
    ("b", "Energy-based detection can be fooled by loud steady noise (fans, music); thresholds are configurable."),
    ("b", "No barge-in: you cannot interrupt KAREN by talking, only with Ctrl+C."),
    ("b", "First reply after the model loads still takes ~14 s to start."),
    ("b", "Displayed/streamed text may include markdown that is stripped only for speech."),
    ("b", "No wake word yet."),

    ("h1", "13. Day 10 recommendations"),
    ("b", "'Hey KAREN' wake word: offline, opt-in, clear on/off and listening indicator, phrase detection on short speech segments (Whisper is already installed)."),
    ("b", "Optional /miccheck to show noise and speech levels and suggest VAD settings."),
    ("b", "Keep the model warm (Ollama keep_alive) to avoid the 14 s first-reply delay."),
]

if __name__ == "__main__":
    n = build_pdf(CONTENT, OUT, "KAREN Day 9 Final Audit Report")
    print(f"Wrote {OUT} ({n} pages)")
