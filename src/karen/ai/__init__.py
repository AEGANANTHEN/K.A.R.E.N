"""AI providers and hybrid model routing module for KAREN.

Planned responsibilities:
- Local inference adapter (Ollama HTTP API).
- Cloud AI provider adapters (optional, when online and configured).
- Hybrid `auto` / `local` / `cloud` AI model router with offline fallback.

Status:
    Day 1 architectural boundary only; inference clients and router logic
    are scheduled for upcoming milestones.
"""
