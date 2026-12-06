# KAREN 35-Day Development Roadmap

Target delivery window: **35 days** on **Windows 11** with **Python 3.11**.

## Phase 1: Foundation & Core Runtime (Days 1–7)
- **Day 1:** Environment inspection, `.venv` setup (Python 3.11), `.gitignore`, `.env.example`, modular `src/karen` skeleton, centralized `karen.config`, initial documentation, and environment tests.
- **Days 2–3:** Core runtime, SQLite schema and migrations (`karen.memory`), structured audit logging and permission policy skeleton (`karen.governance`).
- **Days 4–5:** Local AI readiness (install/verify Ollama, select and test local model) + hybrid AI router (`karen.ai`) supporting `auto`, `local`, and `cloud` modes.
- **Days 6–7:** End-to-end text assistant loop (CLI/core pipeline) with persistent memory and governance checks. *Day 6 done: AI orchestrator, centralized prompts, bounded conversation context, structured results. Day 7 done: streamed replies, conversation management under governance, auto titles, `--doctor` health check. Cloud adapters + `auto`/`local`/`cloud` router moved to Phase 3.*

## Phase 2: Voice & Desktop UI (Days 8–16)
- **Days 8–11:** Voice pipeline (`karen.voice`): microphone capture, manual push-to-talk activation, STT, female TTS voice output, and `"Hey KAREN"` wake-word detection. *Day 8 done: offline female TTS (Zira), Windows STT, governed push-to-talk voice turns. Whisper `base.en` STT added (user-approved download). Day 9 done: stop-on-pause recording, sentence-by-sentence speech, auto-send, hands-free `/talk`. Remaining: wake word (Day 10).*
- **Days 12–16:** Windows 11 desktop UI (`karen.ui`), status indicators (listening, thinking, offline/online), tray integration, and confirmation prompts for governed actions.

## Phase 3: Capabilities & Intelligence (Days 17–28)
- **Days 17–20:** Windows 11 automation (`karen.automation`) gated by `karen.governance` permissions and audit trails.
- **Days 21–23:** Document intelligence (`karen.documents`) for local file parsing, indexing, and summarization.
- **Days 24–26:** Productivity workflows (`karen.productivity`) for tasks, reminders, and briefings.
- **Days 27–28:** Cybersecurity analysis (`karen.security`) for defensive local posture checks and log/IOC inspection.

## Phase 4: Integration, Hardening & Release (Days 29–35)
- **Days 29–31:** Cross-module integration testing, offline resilience validation, latency and memory profiling.
- **Days 32–33:** Security review of permissions, `.env`/secret handling, and audit log completeness.
- **Days 34–35:** Packaging, final Windows 11 acceptance testing, and documentation sign-off.

## Status after the final sprint (2026-12-05)
The remaining phases were compressed into a one-day sprint. Delivered: desktop UI (Phase 2), controlled automation,
document intelligence, productivity and URL-focused cybersecurity (Phase 3), integration testing and packaging
(Phase 4). Deferred: log/IOC/posture security analysis, semantic long-term memory, barge-in voice, OCR for scanned
PDFs, installer/auto-update, cloud streaming. Blocked on user decisions: vision model download, cloud API key.
