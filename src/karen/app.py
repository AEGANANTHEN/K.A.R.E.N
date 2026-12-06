"""KarenApp: one backend object that wires every KAREN capability together.

Used by the desktop GUI (``karen.ui``) and the terminal chat. It owns the
AssistantSession (memory, governance, AI orchestration) and builds the other
services on top of the SAME database, PermissionPolicy and AuditLogger.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Callable

from karen.ai.cloud import HybridRouter, create_provider
from karen.ai.provider import AIProvider
from karen.ai.vision import VisionAnalyzer
from karen.automation import DesktopActions
from karen.commands import CommandReply, route_command
from karen.config import KarenConfig, _parse_env_file, configure_logging, load_config
from karen.documents import DocumentAssistant
from karen.memory import DatabaseManager
from karen.security import URLGuardian
from karen.session import AssistantSession


def app_home() -> Path:
    """Folder holding .env, data/ and logs/ (project root in dev, %LOCALAPPDATA%/KAREN when frozen)."""
    if getattr(sys, "frozen", False):
        home = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "KAREN"
        home.mkdir(parents=True, exist_ok=True)
        return home
    return Path.cwd()


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


class KarenApp:
    def __init__(self, config: KarenConfig | None = None, *, provider: AIProvider | None = None,
                 db: DatabaseManager | None = None, voice_factory: Callable | None = None,
                 actions: DesktopActions | None = None, env: dict | None = None,
                 logger: logging.Logger | None = None) -> None:
        self.config = config or load_config()
        self.env = env if env is not None else {**_parse_env_file(Path(".env")), **os.environ}
        self.logger = logger or logging.getLogger("karen.app")
        self.provider = provider or create_provider(self.config, env=self.env)
        self.session = AssistantSession.create(self.config, ai=self.provider, db=db)
        if isinstance(self.provider, HybridRouter):
            self.provider._audit = self.session.audit
        self.productivity = self.session.productivity
        self.guardian = URLGuardian(self.session.policy, self.session.audit,
                                    reputation_key=self.env.get("KAREN_SAFE_BROWSING_API_KEY", "").strip(),
                                    reputation_enabled=_truthy(self.env.get("KAREN_REPUTATION_ENABLED")))
        self.actions = actions or DesktopActions(self.session.policy, self.session.audit,
                                                 roots=self._roots(), undo_dir=Path("data") / "automation_undo",
                                                 url_checker=self.guardian.analyze)
        self.documents = DocumentAssistant(self.provider, policy=self.session.policy)
        self.vision = VisionAnalyzer(self.config.local_model.base_url, self.env.get("KAREN_VISION_MODEL", ""))
        self._voice_factory = voice_factory
        self._voice = None
        self._voice_error: str | None = None

    def _roots(self) -> list[Path] | None:
        from karen.automation import default_roots
        extra = [Path(p.strip()) for p in self.env.get("KAREN_ALLOWED_DIRS", "").split(";") if p.strip()]
        roots = default_roots() + [p for p in extra if p.is_dir()]
        return roots

    @classmethod
    def create(cls, **kw) -> "KarenApp":
        config = load_config()
        configure_logging(config.logging, enable_file=True)
        root = logging.getLogger("karen")
        for h in list(root.handlers):
            if type(h) is logging.StreamHandler:
                root.removeHandler(h)
        return cls(config, **kw)

    # -- voice ---------------------------------------------------------
    def voice(self):
        if self._voice is None and self._voice_error is None:
            try:
                if self._voice_factory is not None:
                    self._voice = self._voice_factory(self.session)
                else:
                    from karen.voice import WindowsTTS, create_stt_engine
                    from karen.voice.pipeline import VoicePipeline
                    self._voice = VoicePipeline(self.session, stt=create_stt_engine(self.config),
                                                tts=WindowsTTS(self.config))
            except Exception as exc:  # noqa: BLE001 - voice is optional
                self._voice_error = str(exc)
        return self._voice

    @property
    def voice_error(self) -> str | None:
        return self._voice_error

    # -- status ----------------------------------------------------------
    def ai_status(self) -> tuple[bool, str]:
        try:
            self.provider.check_model()
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)
        if isinstance(self.provider, HybridRouter):
            return True, self.provider.describe()
        return True, f"{getattr(self.provider, 'name', 'ai')} / {getattr(self.provider, 'model', '?')} (local)"

    def cloud_status(self) -> str:
        enabled = _truthy(self.env.get("KAREN_CLOUD_ENABLED"))
        has_key = bool(self.env.get("ANTHROPIC_API_KEY", "").strip())
        if enabled and has_key:
            return f"enabled ({self.env.get('KAREN_CLOUD_MODEL') or 'claude-haiku-5-5'}, mode={self.config.ai_mode})"
        return "disabled (local only)" + ("; API key present but KAREN_CLOUD_ENABLED is off" if has_key else "")

    # -- commands --------------------------------------------------------
    def handle_command(self, text: str, confirm) -> CommandReply | None:
        return route_command(self, text, confirm)

    def close(self) -> None:
        self.session.close()
