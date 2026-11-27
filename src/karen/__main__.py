"""CLI entry point for inspecting KAREN's Day 1 configuration and status."""

from __future__ import annotations

import sys

from karen import __version__
from karen.config import load_config


def main() -> int:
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
