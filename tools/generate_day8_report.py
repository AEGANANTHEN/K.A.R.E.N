"""Generate docs/KAREN_Day8_Final_Audit_Report.pdf (stdlib only).

Figures copied from real runs on 2026-12-05 (Windows 11, Python 3.11.5,
project .venv, Ollama llama3.2:3b, built-in Windows speech engines).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_pdf import build_pdf  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "docs" / "KAREN_Day8_Final_Audit_Report.pdf"

CONTENT: list[tuple[str, str]] = [
    ("title", "KAREN - Day 8 Final Audit Report"),
    ("p", "Offline Voice: female text-to-speech, speech-to-text and governed push-to-talk"),
    ("p", "Date: 2026-12-05 | Windows 11, Python 3.11.5 (.venv) | Ollama llama3.2:3b | Microsoft Zira (TTS), Windows en-US dictation (STT)"),
    ("p", "Overall status: COMPLETE (live microphone/speaker test left for the user - see section 9)"),

    ("h1", "1. Executive summary"),
    ("p", "KAREN can now speak with a female voice and understand speech, fully offline, using engines already built into "
          "Windows - no models or packages were downloaded. A governed voice pipeline records only after explicit "
          "push-to-talk consent, transcribes, shows what it heard for confirmation, sends the text through the existing "
          "AssistantSession, and speaks the reply. 199 automated tests pass (164 Day 1-7 + 35 Day 8, including two tests "
          "that run the real Windows engines), and a real voice chain test passed 9/9."),

    ("h1", "2. Day 8 objectives (from roadmap Days 8-11; no separate spec supplied)"),
    ("b", "Female TTS voice output - DONE (WindowsTTS, Microsoft Zira Desktop auto-selected from preferred_voice=female)"),
    ("b", "Speech-to-text - DONE (WindowsSTT, offline dictation; pluggable STTEngine)"),
    ("b", "Manual push-to-talk activation - DONE (/voice in chat, explicit consent)"),
    ("b", "Governance, privacy, configuration, doctor checks, tests, docs - DONE"),
    ("b", "'Hey KAREN' wake word - NOT STARTED (planned for later voice days)"),

    ("h1", "3. Architecture changes"),
    ("code", "/voice -> Enter (consent) -> AudioRecorder.record           [voice.record_audio]\n"
             "       -> WindowsSTT.transcribe(wav), wav deleted         [voice.transcribe]\n"
             "       -> 'Heard: ...' -> user confirms\n"
             "       -> AssistantSession.process_message (unchanged)    [memory.*, ai.generate]\n"
             "       -> WindowsTTS.speak(reply)                         [voice.speak]"),
    ("b", "voice/_powershell.py: constant scripts via -EncodedCommand; all data as base64 JSON over stdin; results as base64 JSON."),
    ("b", "voice/tts.py, voice/stt.py: engine ABCs + Windows System.Speech implementations; prepare_speech_text sanitizes replies before speaking."),
    ("b", "voice/pipeline.py: VoicePipeline (listen/speak/run_turn) with permission checks, audit and recording cleanup."),
    ("b", "config.SpeechConfig; permissions voice.record_audio / voice.transcribe / voice.speak; chat /voice /speak /voices --speak; doctor speech checks."),

    ("h1", "4. Files created"),
    ("b", "src/karen/voice/_powershell.py, tts.py, stt.py, pipeline.py"),
    ("b", "tests/test_day8_voice.py (35 tests), tests/manual_day8_voice_test.py"),
    ("b", "tools/generate_day8_report.py, docs/KAREN_Day8_Final_Audit_Report.pdf"),

    ("h1", "5. Files modified"),
    ("b", "src/karen/config.py (SpeechConfig), src/karen/governance/permissions.py, src/karen/voice/__init__.py"),
    ("b", "src/karen/chat.py (voice commands), src/karen/doctor.py (speech checks)"),
    ("b", ".env.example, README.md, docs/ARCHITECTURE.md, docs/DAILY_PROGRESS.md, docs/DEVELOPMENT_ROADMAP.md"),

    ("h1", "6. Dependencies"),
    ("p", "None added. Uses Windows PowerShell 5.1 + .NET System.Speech (part of Windows) and the existing sounddevice recorder. "
          "Installed voices found: Microsoft David Desktop (male), Microsoft Zira Desktop (female). Recognizer: MS-1033-80-DESK (en-US). "
          "No models downloaded."),

    ("h1", "7. Automated test results (Day 8)"),
    ("p", "tests/test_day8_voice.py: 35 passed (+3 subtests), 0 failed, 0 skipped."),
    ("b", "Speech text preparation and SpeechConfig validation (3)"),
    ("b", "PowerShell runner: output decoding, injection safety (data only on stdin, never in argv/script), timeout/exit/launch errors (3)"),
    ("b", "WindowsTTS with fake runner: female/male/explicit voice selection, fallbacks, payload safety, errors (6)"),
    ("b", "WindowsSTT with fake runner: transcription, confidence, no speech, invalid WAV rejected first, availability (4)"),
    ("b", "VoicePipeline: full turn, consent required, keep/delete recordings, no-speech/STT failures, recorder failure, TTS failure keeps turn, declined confirmation, governance + audit privacy (9)"),
    ("b", "Chat voice commands (5); doctor speech checks (3)"),
    ("b", "REAL Windows engines: Zira -> 16 kHz WAV -> recognizer finds 'joke' and 'computer'; 1 s of silence -> NoSpeechDetectedError (2)"),

    ("h1", "8. Regression test results"),
    ("code", "test_day1_environment.py        6 passed\n"
             "test_day2_governance.py         4 passed\n"
             "test_day2_memory.py             7 passed\n"
             "test_day3_migrations_prefs.py  22 passed\n"
             "test_day3_session.py           17 passed\n"
             "test_day4_audio.py             10 passed\n"
             "test_day5_ai.py                19 passed\n"
             "test_day6_orchestration.py     44 passed\n"
             "test_day7_assistant_loop.py    35 passed\n"
             "test_day8_voice.py             35 passed\n"
             "TOTAL pytest                  199 passed, 0 failed, 0 skipped (+14 subtests)\n"
             "unittest discover             Ran 199 tests: OK\n"
             "compileall OK; import check 34/34 modules"),

    ("h1", "9. Manual verification"),
    ("p", "tests/manual_day8_voice_test.py (default mode: question spoken by Zira into a WAV standing in for the microphone; "
          "real STT, real LLM, real TTS to WAV; temp DB):"),
    ("code", "SPOKEN : Hello Karen. Can you tell me a fun fact about computers?\n"
             "HEARD  : Hello care and and you tell me a fun fact about computers  (conf 0.67, STT 2.0 s)\n"
             "KAREN  : ...the first computer bug was an actual insect ... Harvard Mark II ... 1947 ...  (LLM 19.0 s)\n"
             "SPEECH : 25.3 s of reply audio synthesized (TTS 1.0 s)\n"
             "SPOKEN : What did I just ask you about?\n"
             "HEARD  : What did I just ask you about   (conf 0.54, STT 1.9 s)\n"
             "KAREN  : You asked me to tell you a fun fact about computers.  (LLM 3.3 s)"),
    ("p", "Result: 9/9 PASS (speech recognized both turns, valid 16 kHz mono reply audio, key words recognized, 4 messages in one "
          "conversation, stored user turns = transcripts, context used, temporary recordings deleted)."),
    ("p", "Real CLI: /voices listed David and Zira (Zira selected), /speak status, /voice 99 rejected (max 30 s), exit 0."),
    ("p", "python -m karen --doctor: READY, 14/14 OK (Zira female voice, en-US recognizer, default microphone present)."),
    ("p", "NOT performed by the developer: speaking into the real microphone and listening to the speakers. Run "
          "'tests\\manual_day8_voice_test.py --live' or '/voice' in chat to verify on your hardware."),

    ("h1", "10. Security and privacy audit"),
    ("b", "Microphone is only opened after explicit push-to-talk consent (Enter); recording without consent is refused and audited."),
    ("b", "Recordings are deleted right after transcription (also on failure) unless KAREN_KEEP_RECORDINGS=true."),
    ("b", "Audit records contain durations, counts and confidence only - no transcripts or replies (tested)."),
    ("b", "Command injection prevented: PowerShell scripts are constants; replies, paths and voice names travel only as stdin data (tested with a malicious string)."),
    ("b", "Replies are sanitized before speaking (markdown, code, URLs, control characters removed; length capped)."),
    ("b", "The user confirms each transcript before it is sent, so misrecognitions are not silently acted on."),
    ("b", "All speech processing is local; nothing is sent to external services. Model output is still never executed."),

    ("h1", "11. Problems encountered and fixes"),
    ("b", "Recognizer threw 'No audio input' instead of returning null at end of the WAV -> loop treats InvalidOperationException as end of input."),
    ("b", "A single installed voice/confidence is serialized by PowerShell as an object, not a list -> both shapes handled (tested)."),
    ("b", "Default SAPI WAV format is not the recorder's format -> synthesis forced to 16 kHz mono 16-bit PCM."),

    ("h1", "12. Remaining limitations"),
    ("b", "Built-in dictation accuracy is moderate (e.g. 'Karen' heard as 'care and'; confidence 0.54-0.68)."),
    ("b", "Push-to-talk records a fixed duration (default 5 s), not until silence."),
    ("b", "No wake word ('Hey KAREN') and no continuous hands-free mode yet."),
    ("b", "Speech is blocking: the reply is spoken after it is fully generated; long replies take a while to speak."),
    ("b", "English (en-US) only, matching the installed recognizer."),
    ("b", "Live microphone/speaker behaviour not verified by the developer (requires the user)."),

    ("h1", "13. Day 9 recommendations"),
    ("b", "Decide on accurate STT: approve a small Whisper model download (e.g. faster-whisper 'base.en', ~150 MB) behind the existing STTEngine interface."),
    ("b", "Silence-based end-of-speech detection so push-to-talk stops when you stop talking."),
    ("b", "Interruptible / sentence-by-sentence speech so KAREN starts talking sooner."),
    ("b", "Then the 'Hey KAREN' wake word with an explicit on/off switch and clear listening indicator."),
]

CONTENT += [
    ("h1", "14. Addendum - Whisper speech-to-text (same day, user-approved download)"),
    ("p", "After the report above, the user approved downloading Whisper. faster-whisper 1.2.1 was installed into the "
          ".venv only and the base.en model (141 MB) was downloaded to models/whisper/base.en. KAREN loads it with "
          "local_files_only=True and never downloads at runtime; KAREN_STT_ENGINE=auto selects Whisper when present."),
    ("code", "SAID    : Hello Karen. Can you tell me a fun fact about computers?\n"
             "WINDOWS : Hello care and and you tell me a fun fact about computers\n"
             "WHISPER : Hello, Karen. Can you tell me a fun fact about computers?\n"
             "SAID    : Remind me to submit my digital forensics assignment on Friday.\n"
             "WINDOWS : Brea mind me to submit my digital forensics assignment on Friday\n"
             "WHISPER : Remind me to submit my digital forensics assignment on Friday."),
    ("b", "New: src/karen/voice/whisper_stt.py (WhisperSTT, create_stt_engine), tests/test_day8_whisper.py (12 tests, 2 with the real model)."),
    ("b", "Results: pytest 211 passed, 0 failed; doctor READY 14/14 (Speech recognition: Whisper); real voice chain 9/9 with exact transcripts (confidence 0.72 / 0.83)."),
    ("b", "Dependencies added (venv only): faster-whisper, ctranslate2, onnxruntime, av, tokenizers, huggingface_hub, numpy and their requirements. The limitation 'moderate STT accuracy' in section 12 is resolved for English."),
]

if __name__ == "__main__":
    n = build_pdf(CONTENT, OUT, "KAREN Day 8 Final Audit Report")
    print(f"Wrote {OUT} ({n} pages)")
