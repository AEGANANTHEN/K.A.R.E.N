"""Controlled Windows desktop operations (allowlisted, sandboxed, confirmed, audited)."""

from karen.automation.actions import (
    ACTIONS,
    APPS,
    ActionError,
    ActionRequest,
    ActionResult,
    DesktopActions,
    default_roots,
)
from karen.automation.intents import parse_intent

__all__ = ["ACTIONS", "APPS", "ActionError", "ActionRequest", "ActionResult", "DesktopActions",
           "default_roots", "parse_intent"]
