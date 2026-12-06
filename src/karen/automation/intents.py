"""Deterministic intent parser: user text -> proposed desktop action (or None).

Only the USER's own words (typed or transcribed) are parsed - never model
output. A match is only a *proposal*: DesktopActions still applies governance
and asks for confirmation before anything is opened or changed.
"""

from __future__ import annotations

import re

from karen.automation.actions import APP_ALIASES, APPS, FOLDER_NAMES, KNOWN_SITES, ActionRequest

_POLITE = r"(?:(?:hey |hi |ok )?karen[,!]?\s+)?(?:(?:please|can you|could you|would you)\s+)?"
_FOLDER = "|".join(sorted(FOLDER_NAMES, key=len, reverse=True))

_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(rf"^{_POLITE}lock (?:my |the |this )?(?:pc|computer|screen|laptop|workstation)\W*$"), "lock"),
    (re.compile(rf"^{_POLITE}(?:take|make) a note[:,]?\s+(?:that\s+)?(?P<text>.+?)\s*$"), "note"),
    (re.compile(rf"^{_POLITE}(?:note down|write down)[:,]?\s+(?P<text>.+?)\s*$"), "note"),
    (re.compile(rf"^{_POLITE}(?:search (?:the web|online|google|the internet|on google) for|google|look up)\s+"
                r"(?P<query>.+?)\W*$"), "web_search"),
    (re.compile(rf"^{_POLITE}(?:open|go to|visit|browse to|launch)\s+(?:the )?(?:website |site )?"
                r"(?P<site>(?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?)\W*$"), "website"),
    (re.compile(rf"^{_POLITE}undo (?:the )?(?:last )?organi[sz](?:e|ation)\W*$"), "undo"),
    (re.compile(rf"^{_POLITE}(?:organi[sz]e|tidy(?: up)?|clean up|sort)\s+(?:my |the )?(?P<folder>{_FOLDER}|[a-z]:\\.+?)"
                r"(?: folder)?\W*$"), "organize"),
    (re.compile(rf"^{_POLITE}(?:list|show)(?: me)?(?: (?:the )?(?:files|contents|everything))?(?: (?:in|of))?\s+"
                rf"(?:my |the )?(?P<folder>{_FOLDER}|[a-z]:\\.+?)(?: folder)?\W*$"), "list"),
    (re.compile(rf"^{_POLITE}(?:search|find|look)(?: for)?(?: (?:a |the |my )?files?)?(?: (?:named|called))?\s+"
                rf"(?P<query>.+?)(?: in (?:my |the )?(?P<folder>{_FOLDER}|[a-z]:\\.+?)(?: folder)?)?\W*$"), "search"),
    # Only something that looks like a path ("C:\..." or "name.ext"), so "open file explorer" opens the app.
    (re.compile(rf"^{_POLITE}open (?:the )?file\s+(?P<path>[a-z]:\\.+?|\S+\.[a-z0-9]{{1,5}})\W*$"), "open_file"),
    (re.compile(rf"^{_POLITE}open (?:my |the )?(?P<folder>{_FOLDER})(?: folder)?\W*$"), "open_folder"),
    (re.compile(rf"^{_POLITE}(?:open|launch|start|run)\s+(?:the |my )?(?P<app>[a-z ]+?)(?: app| application)?\W*$"),
     "open_app"),
]


def parse_intent(text: str, resolve_folder=None) -> ActionRequest | None:
    """Return a proposed ActionRequest for recognised desktop commands, else None.

    ``resolve_folder`` maps a folder word/path to an absolute path string
    (DesktopActions.resolve_folder_name); without it folder names are passed through.
    """
    raw = " ".join(str(text or "").strip().split())
    low = raw.lower()
    if not low or len(low) > 300:
        return None

    def folder(value: str | None) -> str | None:
        if not value:
            return None
        original = raw[low.find(value):low.find(value) + len(value)] if value in low else value
        if resolve_folder is None:
            return original
        try:
            return str(resolve_folder(original))
        except ValueError:
            return original  # validation reports the problem later

    for pattern, kind in _PATTERNS:
        m = pattern.match(low)
        if not m:
            continue
        if kind == "lock":
            return ActionRequest("lock_screen", {})
        if kind == "note":
            start = low.find(m.group("text"))
            return ActionRequest("take_note", {"text": raw[start:start + len(m.group("text"))]})
        if kind == "web_search":
            return ActionRequest("web_search", {"query": m.group("query").strip().strip("'\"")})
        if kind == "website":
            return ActionRequest("open_website", {"url": m.group("site")})
        if kind == "undo":
            return ActionRequest("undo_organize", {})
        if kind == "organize":
            return ActionRequest("organize_folder", {"path": folder(m.group("folder"))})
        if kind == "list":
            return ActionRequest("list_directory", {"path": folder(m.group("folder"))})
        if kind == "search":
            query = m.group("query").strip().strip("'\"")
            if not query or query in ("files", "file"):
                return None
            params = {"query": query}
            if m.group("folder"):
                params["root"] = folder(m.group("folder"))
            return ActionRequest("search_files", params)
        if kind == "open_file":
            start = low.find(m.group("path"))
            return ActionRequest("open_file", {"path": raw[start:start + len(m.group("path"))].strip('"')})
        if kind == "open_folder":
            return ActionRequest("open_folder", {"path": folder(m.group("folder"))})
        if kind == "open_app":
            app = m.group("app").strip()
            app = APP_ALIASES.get(app, app)
            if app in APPS:
                return ActionRequest("open_app", {"app": app})
            if app in KNOWN_SITES:
                return ActionRequest("open_website", {"url": KNOWN_SITES[app]})
            return None  # "open the door" etc. -> let the AI answer
    return None
