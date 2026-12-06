"""CLI entry point for KAREN.

    python -m karen            show the active configuration summary (Day 1)
    python -m karen --doctor   read-only health check (Day 7)
    python -m karen.chat       interactive chat (Days 5-7)
"""

from __future__ import annotations

import argparse
import sys

from karen import __version__
from karen.config import load_config


def _summary() -> int:
    """Print active configuration preferences without starting runtime services."""
    config = load_config()
    print(f"{config.assistant_name} v{__version__} (Python {sys.version.split()[0]})")
    print(f"  personality     : {config.personality}")
    print(f"  preferred_voice : {config.preferred_voice} (preference only; TTS not yet implemented)")
    print(f"  activation_mode : {config.activation_mode}")
    print(f"  wake_word       : {config.wake_word} (preference only; detector not yet implemented)")
    print(f"  ai_mode         : {config.ai_mode}")
    print(f"  local_model     : {config.local_model.provider} / {config.local_model.model}")
    print(f"  database        : {config.database.path}")
    print(f"  log_file        : {config.logging.log_file_path} ({config.logging.level})")
    print(
        f"  audio           : {config.audio.sample_rate}Hz, {config.audio.channels}ch, "
        f"max={config.audio.max_duration_seconds}s, dir={config.audio.output_dir}"
    )
    conv = config.conversation
    print(
        f"  conversation    : history={conv.max_history_messages} msgs, "
        f"context={conv.max_context_chars} chars, timeout={config.local_model.timeout_seconds}s"
    )
    print("\n  Run 'python -m karen --doctor' for a health check, 'python -m karen.chat' to chat.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m karen", description="KAREN assistant")
    parser.add_argument("--doctor", action="store_true", help="run a read-only health check")
    args = parser.parse_args([] if argv is None else argv)
    if args.doctor:
        from karen.doctor import main as doctor_main
        return doctor_main()
    return _summary()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
