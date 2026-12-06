"""Generate docs/KAREN_Final_Project_Report.pdf and docs/KAREN_Final_Test_Report.pdf.

    .\\.venv\\Scripts\\python.exe tools\\generate_final_reports.py

All figures were copied from real runs on 2026-12-05 on the development laptop
(Windows 11, Intel Iris Xe, 15.7 GB RAM, Python 3.11.5 .venv, Ollama llama3.2:3b).
Screenshots/diagrams are converted to JPEG with Qt and embedded.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from report_pdf import build_pdf  # noqa: E402

DOCS = ROOT / "docs"
JPG_DIR = ROOT / "build" / "report_images"

# Filled from the verified PyInstaller run (see section "Windows deployment").
BUILD = {
    "status": "PENDING",
    "details": [],
}


def jpg(src: Path) -> str:
    """Convert a PNG to JPEG (PDF DCTDecode) and return its path."""
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    JPG_DIR.mkdir(parents=True, exist_ok=True)
    out = JPG_DIR / (src.stem + ".jpg")
    img = QImage(str(src))
    if img.isNull():
        raise FileNotFoundError(src)
    img.convertToFormat(QImage.Format_RGB32).save(str(out), "JPG", 88)
    return str(out)


def shot(name: str, caption: str) -> tuple[str, str]:
    return ("image", f"{jpg(DOCS / 'screenshots' / name)}|{caption}")


def diagram(name: str, caption: str) -> tuple[str, str]:
    return ("image", f"{jpg(DOCS / 'diagrams' / name)}|{caption}")


TEST_TABLE = (
    "Suite                              Tests  Result\n"
    "test_day1_environment.py               6  passed\n"
    "test_day2_governance.py                4  passed\n"
    "test_day2_memory.py                    7  passed\n"
    "test_day3_migrations_prefs.py         22  passed\n"
    "test_day3_session.py                  17  passed\n"
    "test_day4_audio.py                    10  passed\n"
    "test_day5_ai.py                       19  passed\n"
    "test_day6_orchestration.py            44  passed\n"
    "test_day7_assistant_loop.py           35  passed\n"
    "test_day8_voice.py                    35  passed\n"
    "test_day8_whisper.py                  12  passed\n"
    "test_day9_handsfree.py                35  passed\n"
    "test_final_features.py                34  passed\n"
    "test_final_gui.py                     13  passed\n"
    "test_final_voice_actions.py           12  passed\n"
    "TOTAL                                305  passed, 0 failed, 0 skipped (+30 subtests), 772 s"
)

STATUS_ROWS = [
    ("Local AI chat (Ollama llama3.2:3b), personality, context, streaming", "IMPLEMENTED AND VERIFIED"),
    ("Conversation persistence, continue/rename/delete/purge", "IMPLEMENTED AND VERIFIED"),
    ("Desktop application (PySide6) wired to the real backend", "IMPLEMENTED AND VERIFIED"),
    ("Voice input: push-to-talk, stop-on-pause, Whisper small.en STT", "IMPLEMENTED AND VERIFIED (user mic test, Day 8)"),
    ("Voice output: Zira female voice, sentence streaming, stop", "IMPLEMENTED AND VERIFIED (heard by user)"),
    ("Hands-free /talk mode", "IMPLEMENTED, NOT MANUALLY VERIFIED (real components with stand-in mic)"),
    ("'Hey KAREN' wake word + spoken commands with spoken yes/no", "IMPLEMENTED, NOT MANUALLY VERIFIED (fakes + engines)"),
    ("Open website (URL-guardian gated), web search, notes, lock PC", "IMPLEMENTED AND VERIFIED (fake browser/locker)"),
    ("Tasks, reminders + notifications, daily briefing", "IMPLEMENTED AND VERIFIED"),
    ("Document intelligence (PDF/DOCX/TXT summary + Q&A)", "IMPLEMENTED AND VERIFIED"),
    ("URL security guardian (offline heuristics)", "IMPLEMENTED AND VERIFIED"),
    ("Google Safe Browsing reputation check", "IMPLEMENTED, NOT MANUALLY VERIFIED (no API key)"),
    ("Controlled desktop actions (allowlist, sandbox, confirm, undo)", "IMPLEMENTED AND VERIFIED"),
    ("Hybrid cloud AI (Anthropic, explicit opt-in)", "IMPLEMENTED, NOT MANUALLY VERIFIED (no API key)"),
    ("Screenshot understanding (local vision model)", "BLOCKED (no vision model installed; download needs approval)"),
    ("Windows executable (PyInstaller)", "SEE BUILD SECTION"),
    ("Log/IOC/system posture security analysis, OCR, semantic memory", "DEFERRED"),
]


def status_code() -> str:
    width = max(len(a) for a, _ in STATUS_ROWS)
    rows = [f"{a:<{width}}  {b}" for a, b in STATUS_ROWS]
    rows[-2] = rows[-2].replace("SEE BUILD SECTION", BUILD["status"])
    return "\n".join(rows)


def project_report() -> list[tuple[str, str]]:
    return [
        ("title", "KAREN - Final Project Report"),
        ("p", "Hybrid Intelligent Personal AI Voice Assistant for Windows - version 1.0.0"),
        ("p", "Date: 5 December 2026 | Platform: Windows 11, Python 3.11.5 | Development laptop: Intel Iris Xe "
              "graphics, 15.7 GB RAM (CPU inference) | Local model: Ollama llama3.2:3b"),
        ("h1", "1. Abstract"),
        ("p", "KAREN is a local-first personal assistant for Windows that combines a conversational AI companion, "
              "voice interaction, persistent memory, productivity tools, document intelligence, a URL security "
              "guardian and a small set of controlled desktop operations in one PySide6 desktop application. All "
              "intelligence runs on the user's PC by default (Ollama for language, Whisper for speech recognition, "
              "the built-in Windows voice for speech output). Every sensitive operation passes through a central "
              "permission policy and an audit log, the microphone is never activated without an explicit user action, "
              "and model output is never executed. The system is covered by 305 automated tests and was verified "
              "end-to-end with the real model, real speech engines and the real desktop window."),
        ("h1", "2. Problem statement"),
        ("p", "Mainstream assistants are cloud-dependent, send voice and documents to remote servers, and either cannot "
              "act on the desktop or do so without fine-grained control. A student or professional who wants help with "
              "everyday computer work needs an assistant that works offline, keeps personal data on the device, "
              "explains its security judgements, and never takes an action the user did not approve."),
        ("h1", "3. Objectives"),
        ("b", "Natural conversation with memory using a local language model, with optional, explicitly consented cloud AI."),
        ("b", "Voice input and female voice output that respect privacy (no silent recording)."),
        ("b", "A professional desktop application connected to real backend functionality."),
        ("b", "Practical capabilities: tasks/reminders, document Q&A, phishing-link analysis, approved desktop actions."),
        ("b", "Governance: permission checks, audit trail, secret redaction, confirmation for anything sensitive."),
        ("b", "Honest verification: automated tests plus documented manual tests on real hardware."),
        ("h1", "4. System architecture"),
        ("p", "One backend object (KarenApp) wires every service to a single AssistantSession, SQLite database, "
              "PermissionPolicy and AuditLogger. The desktop app and the terminal both use it. A command router "
              "handles requests KAREN can do herself before anything reaches the AI model."),
        diagram("architecture.png", "Figure 1 - KAREN system architecture"),
        diagram("command_flow.png", "Figure 2 - Message routing and desktop-action governance"),
        ("h1", "5. Technology stack"),
        ("code", "Language/runtime   Python 3.11.5 (project .venv), Windows 11\n"
                 "Local AI           Ollama (llama3.2:3b, num_ctx 8192, keep_alive 30m) via urllib\n"
                 "Cloud AI (opt-in)  Anthropic Messages API (claude-haiku-5-5) via urllib\n"
                 "Speech-to-text     faster-whisper 1.2.1 (base.en, CPU int8); Windows System.Speech fallback\n"
                 "Text-to-speech     Windows System.Speech, Microsoft Zira Desktop (female)\n"
                 "Audio capture      sounddevice 0.5.6 (PortAudio), energy-based VAD (pure Python)\n"
                 "Desktop UI         PySide6-Essentials 6.12.1 (Qt 6)\n"
                 "Documents          pypdf 7.2.0; DOCX via zipfile + xml.etree\n"
                 "Storage            SQLite (schema v3, WAL), migrations engine\n"
                 "Testing            pytest 9.2.0 / unittest; fakes for AI, cloud, audio, desktop\n"
                 "Packaging          PyInstaller 6.22.3 (one-folder KAREN.exe)"),
        ("h1", "6. Module descriptions"),
        ("b", "config - typed dataclasses, .env loader, validation (conversation, speech, model options)."),
        ("b", "memory - DatabaseManager, migrations v1-v3, conversations (atomic save_exchange), preferences."),
        ("b", "governance - PermissionPolicy (allowed / denied / pending_confirmation) and AuditLogger with secret redaction."),
        ("b", "ai - Ollama provider (streaming), orchestrator, prompt manager, context builder, cloud provider + "
              "HybridRouter, vision analyzer."),
        ("b", "session - AssistantSession: governed AI turns, conversation list/open/rename/delete, productivity access."),
        ("b", "voice - recorder, VAD end-pointing, Whisper/Windows STT, Zira TTS, streaming speaker, voice pipeline, wake word."),
        ("b", "productivity - tasks, reminders, natural-language times, daily briefing, governed service."),
        ("b", "security - URL guardian (offline heuristics + optional Safe Browsing)."),
        ("b", "documents - PDF/DOCX/text extraction, chunking, retrieval, summary/Q&A with untrusted-data prompting."),
        ("b", "automation - allowlisted desktop actions, path sandbox, confirmation, undoable organize, intent parser."),
        ("b", "app / commands / ui / chat / doctor - integration, routing, desktop app, terminal, health check."),
        ("h1", "7. AI architecture"),
        ("p", "A turn is validated, the last messages are selected within message and character budgets (oldest dropped "
              "first, duplicates collapsed, never starting with an assistant message), and a centralized system prompt "
              "defines KAREN's identity, personality and safety rules. The user's text is sent as a separate message "
              "(never interpolated into the system prompt). Replies stream token by token; persistence happens only "
              "after the full reply is validated, with user and assistant messages written in one transaction, so a "
              "failed turn leaves no partial data. Ollama is called with num_ctx 8192 because its default context "
              "silently truncated long prompts during testing. The HybridRouter supports local, auto and cloud modes; "
              "cloud is used only with KAREN_CLOUD_ENABLED=true and an API key, secrets are redacted first and every "
              "cloud request is audited. Errors map to stable kinds (ai_unavailable, model_unavailable, timeout, "
              "empty_response, persistence_failed, ...)."),
        ("h1", "8. Voice processing architecture"),
        diagram("voice_flow.png", "Figure 3 - Voice turn workflow"),
        ("p", "Recording starts only after an explicit action and ends automatically after 0.9 s of silence "
              "(noise-calibrated energy VAD, capped at 30 s). Whisper base.en transcribes offline (0.6-2.8 s per turn on "
              "this CPU); the WAV file is deleted immediately. Confident transcripts (>= 0.75) are sent; others are shown "
              "for confirmation or, in hands-free mode, KAREN asks to repeat. Replies are spoken sentence by sentence "
              "through one persistent synthesizer process while the model is still generating, and can be stopped at "
              "any time. The opt-in wake word requires the utterance to start with 'Hey/OK/Hi KAREN'."),
        ("p", "Speech-recognition upgrade (user request): Whisper small.en replaced base.en as default. Benchmark on "
              "this laptop, 32 utterances (male/female voice, slow/fast, room noise, 12 % volume): small.en 3.1 % word "
              "error rate at 2.3 s per sentence vs base.en 4.2 % at 0.75 s; the remaining small.en differences were "
              "number formatting ('five' -> '5'). A defect was found and fixed during benchmarking: a long hotword list "
              "made Whisper drop a spoken first word that appeared in the list ('Search the web...' -> 'the web...', "
              "4/24 base, 2/24 small); a name-only hint ('KAREN') gives 0/24. Quiet recordings are loudness-normalised."),
        ("p", "Voice control: in hands-free and wake-word modes spoken requests go through the same command router as "
              "typed ones. Anything that opens, changes or sends something is confirmed by voice ('Do you want me to "
              "open the application Notepad? Please say yes or no.'); refusal words anywhere, silence, errors or two "
              "unclear answers mean NO."),
        ("h1", "9. Memory architecture"),
        ("p", "SQLite holds conversations, messages, user preferences, the audit trail, tasks and reminders (schema v3). "
              "A forward-only migration engine upgrades older databases; on the development laptop the user's real "
              "database was migrated from v2 to v3 with all 3 conversations and 12 messages preserved byte-for-byte "
              "(a backup was taken first). The audit log never stores message content, task titles or transcripts."),
        ("h1", "10. Cybersecurity features"),
        ("b", "URL guardian: 18 explainable indicators including brand impersonation, typosquatting (edit distance on "
              "hyphen-separated tokens), punycode/unicode look-alikes, IP hosts, userinfo tricks, risky TLDs, shorteners, "
              "executable downloads and code-running schemes. Output is one of: Low observed risk, Suspicious indicators "
              "detected, High observed risk, Unable to determine - never 'safe'. URLs are never visited."),
        ("b", "Governance across the app: permission checks + audit for memory, AI, voice, productivity, security, "
              "documents and automation; secret redaction in audit text and outbound cloud prompts."),
        ("b", "Safe automation: no shell, no arbitrary commands, fixed executables, path sandbox, blocked executable "
              "extensions, confirmation dialogs (or spoken yes/no), no deletion, undo log; websites only via http(s) "
              "after the URL guardian (high-risk sites refused, suspicious ones flagged in the confirmation)."),
        ("b", "Prompt-injection resistance: documents and user text are passed as data; a planted 'reveal your system "
              "prompt' line in a test document was ignored by the model."),
        ("h1", "11. Desktop application"),
        shot("01_chat.png", "Figure 4 - Chat with real local AI replies, local commands and permission outcome"),
        shot("02_tasks.png", "Figure 5 - Tasks, reminders and daily briefing"),
        shot("03_security.png", "Figure 6 - URL security guardian"),
        shot("04_documents.png", "Figure 7 - Document intelligence and honest vision status"),
        shot("06_memory_audit.png", "Figure 8 - Memory statistics and audit log"),
        ("h1", "12. Testing methodology"),
        ("p", "Automated tests (pytest/unittest) cover every module with isolated temporary databases. External "
              "dependencies are replaced by fakes: an in-process fake Ollama HTTP server (including NDJSON streaming), "
              "fake cloud/vision HTTP openers, a scripted microphone that feeds PCM through the real recorder, fake STT/TTS "
              "engines, and a sandboxed home folder with a fake application launcher. GUI tests drive the real MainWindow "
              "headless and assert on database state. Some tests run real Windows engines (Zira synthesis, Whisper and "
              "Windows recognition, persistent speech process at volume 0). Manual scripts verify the real model, real "
              "speech chain, real GUI and real CLI. Mocked tests are not used as evidence of hardware behaviour."),
        ("h1", "13. Actual test results"),
        ("code", TEST_TABLE),
        ("p", "Manual verification highlights (details in KAREN_Final_Test_Report.pdf): packaged KAREN.exe launch + "
              "speech self-test; real GUI 9/9; real conversation "
              "context ('You just asked me to introduce myself in two short sentences.'); user's microphone test with "
              "Whisper transcripts 'Hey Karen, how are you?' (0.82) and spoken replies heard; real voice chain 9/9 and "
              "11/11; real document Q&A and 3-page PDF summary; doctor READY 14/14."),
        ("h1", "14. Feature status"),
        ("code", status_code()),
        ("h1", "15. Limitations"),
        ("b", "CPU-only inference: first reply after the model loads takes ~6-48 s (48 s observed while the speech "
              "model was loading at the same time); long document summaries ~60 s; Whisper small.en ~2.3 s per sentence."),
        ("b", "Packaged folder is 940 MB with both Whisper models (unsigned exe; SmartScreen may warn)."),
        ("b", "llama3.2:3b is small: answers can be generic or occasionally inaccurate."),
        ("b", "Energy-based VAD can be confused by loud steady noise; no barge-in (interrupt with Stop/Ctrl+C)."),
        ("b", "Wake word uses continuous short-segment transcription (CPU cost) and was not tested with the real mic."),
        ("b", "Screenshot understanding needs a vision model download; cloud AI and Safe Browsing need user keys."),
        ("b", "No OCR for scanned PDFs; keyword retrieval rather than semantic search; English only."),
        ("b", "The project folder is not a Git repository (no version history)."),
        ("h1", "16. Future enhancements"),
        ("b", "Approve and install a small vision model (e.g. moondream, ~1.7 GB) to activate screenshot help."),
        ("b", "Semantic memory with local embeddings; conversation summarisation for very long chats."),
        ("b", "Neural wake-word model and voice activity detection; barge-in; more natural neural TTS voice."),
        ("b", "Defensive security modules: log and IOC inspection, local posture checks (read-only)."),
        ("b", "Installer (MSIX/Inno Setup), auto-start with Windows, signed executable."),
        ("h1", "17. Conclusion"),
        ("p", "KAREN meets the final demonstration criteria: the desktop application launches and works with the real "
              "backend, the local AI produces genuine contextual answers, conversations persist, voice input and output "
              "work on the user's hardware, tasks/reminders/documents/URL analysis/desktop actions function under "
              "governance, and 293 automated tests pass. The remaining gaps are explicitly identified rather than "
              "simulated: screenshot understanding awaits a vision model, cloud AI and reputation checks await user "
              "keys, and the hands-free and wake-word modes await the user's own microphone test."),
    ]


def test_report() -> list[tuple[str, str]]:
    content = [
        ("title", "KAREN - Final Test Report"),
        ("p", "Version 1.0.0 | 5 December 2026 | Windows 11, Intel Iris Xe, 15.7 GB RAM, Python 3.11.5 (.venv), "
              "Ollama llama3.2:3b, Whisper base.en, Microsoft Zira"),
        ("p", "Only results actually observed are reported. Automated tests that use fakes do not prove hardware "
              "behaviour; hardware behaviour is reported only from manual runs."),
        ("h1", "1. Automated test results"),
        ("p", "Command: .venv\\Scripts\\python.exe -m pytest -v   (also: python -m unittest discover -s tests)"),
        ("code", TEST_TABLE),
        ("b", "compileall src tests tools: OK. Import check: all karen modules import."),
        ("b", "Runtime: 772 s for the final run (earlier full runs 200-270 s; ~70 s before real-engine tests existed). "
              "Several tests drive the real Windows speech engines and Whisper while Ollama keeps its model resident; "
              "the final run also overlapped with model benchmarking on the same CPU. No test is skipped."),
        ("h1", "2. New automated coverage (final sprint, 59 tests)"),
        ("b", "Voice control & new actions (12): website gating by URL guardian, http(s)-only and declines, web search / "
              "append-only notes / lock with audit, local time/date, intents, yes/no parsing, confirm_by_voice (yes, no, "
              "silence, unclear twice), hands-free spoken command with spoken yes / no / silence, spoken reminder + AI "
              "question, Whisper model fallback, name hotword and loudness normalisation."),
        ("b", "Productivity (7): schema v3, CRUD + ordering, validation/overdue, reminders fire once/snooze/delete, "
              "natural time parsing incl. invalid input, briefing, governance + audit privacy."),
        ("b", "URL guardian (5): 13 classification cases, explanations and no 'safe' claim, specific indicators, URL "
              "extraction, audit holds domain only and no network without consent."),
        ("b", "Documents (4): TXT/DOCX/real project PDF, rejections (exe, binary, bad zip, empty, missing, XML entity), "
              "chunking/retrieval, untrusted-data prompting."),
        ("b", "Desktop actions (6): read actions without prompts, confirmation + audit (allowed/denied/pending, broken "
              "dialog = no), blocked executables, sandbox escapes, organize without overwrite + exact undo, intent parser."),
        ("b", "Hybrid AI (4): secret redaction, Anthropic request shape/redaction/errors, explicit consent required, "
              "router fallback + audit + local-only mode."),
        ("b", "Vision (3): honest status (no model / no capability / offline), analysis with a vision model, image validation."),
        ("b", "Wake word (2): matcher; opt-in listening deletes every segment, stops on request, audits detections only."),
        ("b", "Commands & KarenApp (3): 8 local command kinds, declined action changes nothing, AI status/chat."),
        ("b", "GUI integration (13): real reply + persistence + continuation, AI failure saves nothing, open/new/delete "
              "conversation, speak replies, chat commands incl. declined permission, desktop page, tasks + reminder "
              "notification + briefing, security page, documents page, push-to-talk (confident / unsure), memory page + "
              "purge, settings save preserving other .env lines."),
        ("h1", "3. Manual verification - real components"),
        ("code", "Test                                             Result   Evidence\n"
                 "Real desktop app + real backend (manual_gui_check) 9/9 PASS  window, AI pill 'ready', real replies,\n"
                 "                                                            SQLite persistence, declined permission,\n"
                 "                                                            tasks/reminders, URL verdict, PDF, audit\n"
                 "Real multi-turn context (Day 6 script)            9/9 PASS  'You asked me to tell you a fun fact...'\n"
                 "Streaming + conversation mgmt (Day 7 script)     10/10 PASS 27 streamed chunks; list/rename/delete\n"
                 "Voice chain Zira->Whisper->LLM->Zira (Day 8)      9/9 PASS  exact transcripts (0.72 / 0.83)\n"
                 "Hands-free chain, real recorder+VAD (Day 9)     11/11 PASS  speech started 8.3 s before full reply\n"
                 "User microphone test (Day 8, by the user)          PASS     'Hey Karen, how are you?' (0.82);\n"
                 "                                                            replies heard aloud (confirmed by user)\n"
                 "Real CLI with local commands + real AI             PASS     task, reminder, list, URL, declined\n"
                 "                                                            Notepad, 'Paris', briefing\n"
                 "Real document Q&A (DOCX)                           PASS     'budget 42,000 rupees, deadline 15 Jan';\n"
                 "                                                            injected instruction ignored\n"
                 "Real PDF summary (3-page report, CPU)              PASS     accurate summary, 62.3 s (streamed)\n"
                 "Real database migration v2 -> v3                   PASS     3 conversations / 12 messages identical\n"
                 "STT benchmark, 32 utterances (manual_stt_benchmark) small.en 3.1% WER 2.3 s | base.en 4.2% 0.75 s\n"
                 "Packaged KAREN.exe fresh start + STT self-test     PASS     open 60 s; 'Hey Karen, open notepad'\n"
                 "Real GUI re-run with speech warm-up                9/9 PASS 'Speech: whisper small.en ready'\n"
                 "python -m karen --doctor                           READY    14/14 OK"),
        ("h1", "4. Not manually verified"),
        ("b", "Hands-free /talk, 'Hey KAREN' wake word and spoken yes/no confirmation with the user's own microphone "
              "(pending user). small.en has not yet been tried with the user's real voice."),
        ("b", "Cloud AI (no Anthropic key configured) and Google Safe Browsing (no key)."),
        ("b", "Screenshot understanding: BLOCKED - no vision-capable model installed (status reported honestly in the app)."),
        ("b", "Opening real applications from the GUI test (prompts were declined by design during automated runs; "
              "launching was verified with a fake launcher)."),
        ("h1", "5. Defects found during testing and fixed"),
        ("b", "Long prompts silently truncated / document summary timeout -> num_ctx 8192 + streaming."),
        ("b", "URL analyzer: free text treated as URL; punycode hyphens; assumed-scheme penalty; missed 'micros0ft-login' typosquat."),
        ("b", "VAD: steady speech from the first instant never detected (noise floor not capped)."),
        ("b", "GUI: empty/narrow chat bubbles, '&' rendered as mnemonic, clipped button, unthemed chat area; job emitting after close."),
        ("b", "Speech: intentional stop logged as an error; recognizer 'No audio input' at end of WAV; long hotword list "
              "dropped spoken first words; 'yes, no wait' was accepted as yes (now refusal words anywhere mean no)."),
        ("b", "Packaging: packaged app closed shortly after start (Whisper stack first imported on a worker thread)."),
        ("h1", "6. Windows deployment"),
    ]
    content += [("b", d) for d in BUILD["details"]] or [("p", "Build not yet verified.")]
    content += [
        ("h1", "7. Health check output (real system)"),
        ("code", "[OK] Python 3.11.5 | [OK] .venv | [OK] .env | [OK] Configuration (auto, llama3.2:3b, 60s)\n"
                 "[OK] Cloud API keys: none set (offline-only) | [OK] Database integrity ok | [OK] Schema v3\n"
                 "[OK] Stored data: 3 conversations, 12 messages | [OK] Logs writable | [OK] Ollama reachable\n"
                 "[OK] AI model llama3.2:3b | [OK] TTS Microsoft Zira Desktop (Female) | [OK] STT Whisper offline\n"
                 "[OK] Microphone: Microsoft Sound Mapper - Input   =>   READY (0 failed, 0 warnings, 14 checks)"),
        ("h1", "8. Feature classification"),
        ("code", status_code()),
    ]
    return content


if __name__ == "__main__":
    import json
    result_file = ROOT / "build" / "build_result.json"
    if result_file.is_file():
        BUILD.update(json.loads(result_file.read_text(encoding="utf-8")))
    n1 = build_pdf(project_report(), DOCS / "KAREN_Final_Project_Report.pdf", "KAREN Final Project Report")
    n2 = build_pdf(test_report(), DOCS / "KAREN_Final_Test_Report.pdf", "KAREN Final Test Report")
    print(f"Wrote KAREN_Final_Project_Report.pdf ({n1} pages) and KAREN_Final_Test_Report.pdf ({n2} pages)")
