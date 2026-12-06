"""Controlled Windows desktop operations.

Security model
--------------
- **Allowlisted actions only** (``ACTIONS``); there is no generic "run command".
- **Allowlisted applications** launched by fixed executable names with
  ``shell=False``; user/model text never becomes part of a command line.
- **Path sandbox**: every path is resolved (symlinks/``..`` collapsed) and must lie
  inside an allowed root (Desktop, Documents, Downloads, Pictures, Music,
  Videos + ``KAREN_ALLOWED_DIRS``).
- **Risk levels**: ``read`` actions (list/search) run directly; ``open`` and
  ``modify`` actions go through ``PermissionPolicy`` (automation =>
  pending_confirmation) and execute ONLY if the user confirms.
- **No destructive operations**: organizing moves files into sub-folders, never
  deletes or overwrites, and writes an undo log.
- Every request, confirmation, refusal and result is audited (no file contents).
- Requests come from the deterministic intent parser or the UI - never from model output.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import webbrowser
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote_plus, urlsplit

from karen.governance.permissions import PermissionDecision

# name -> (display name, argv). Fixed executables only; no arguments from users.
APPS: dict[str, tuple[str, list[str]]] = {
    "notepad": ("Notepad", ["notepad.exe"]),
    "calculator": ("Calculator", ["calc.exe"]),
    "paint": ("Paint", ["mspaint.exe"]),
    "file explorer": ("File Explorer", ["explorer.exe", str(Path.home())]),  # opens your user folder
    "task manager": ("Task Manager", ["taskmgr.exe"]),
    "snipping tool": ("Snipping Tool", ["snippingtool.exe"]),
    "settings": ("Windows Settings", ["explorer.exe", "ms-settings:"]),
    "control panel": ("Control Panel", ["control.exe"]),
}
APP_ALIASES = {"calc": "calculator", "explorer": "file explorer", "files": "file explorer",
               "mspaint": "paint", "taskmgr": "task manager", "screenshot tool": "snipping tool",
               "snip": "snipping tool", "windows settings": "settings", "text editor": "notepad"}

BLOCKED_OPEN_EXTENSIONS = {
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi",
    ".msp", ".scr", ".pif", ".lnk", ".url", ".hta", ".cpl", ".jar", ".reg", ".inf", ".dll", ".sys", ".appx",
    ".msix", ".iso", ".img", ".vhd", ".vhdx", ".application", ".gadget", ".scf",
}
ORGANIZE_CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".svg", ".tif", ".tiff", ".ico"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".xls", ".xlsx", ".csv", ".ppt", ".pptx"},
    "Audio": {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".wma"},
    "Video": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"},
    "Code": {".py", ".ipynb", ".c", ".cpp", ".h", ".java", ".cs", ".html", ".css", ".json", ".xml", ".yaml", ".yml",
             ".sql", ".sh"},
    "Installers": {".exe", ".msi", ".msix", ".appx"},
}
KNOWN_SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "github": "https://github.com", "wikipedia": "https://www.wikipedia.org", "linkedin": "https://www.linkedin.com",
    "whatsapp": "https://web.whatsapp.com", "outlook": "https://outlook.live.com", "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com", "netflix": "https://www.netflix.com", "amazon": "https://www.amazon.in",
}
SEARCH_URL = "https://www.google.com/search?q="
NOTES_FOLDER = "KAREN Notes"
MAX_NOTE = 2000
MAX_LIST = 500
MAX_SEARCH_RESULTS = 100
SEARCH_TIME_BUDGET = 6.0


class ActionError(ValueError):
    """The action request is invalid or not allowed."""


def default_roots() -> list[Path]:
    home = Path.home()
    roots = [home / n for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")]
    one_drive = os.environ.get("OneDrive")
    if one_drive:
        roots += [Path(one_drive) / n for n in ("Desktop", "Documents", "Pictures")]
    return [r for r in roots if r.is_dir()]


FOLDER_NAMES = {"desktop": "Desktop", "documents": "Documents", "docs": "Documents", "downloads": "Downloads",
                "download": "Downloads", "pictures": "Pictures", "photos": "Pictures", "music": "Music",
                "videos": "Videos"}


@dataclass(frozen=True)
class ActionRequest:
    action: str
    params: dict[str, Any] = field(default_factory=dict)

    def describe(self) -> str:
        p = self.params
        return {
            "open_app": lambda: f"Open the application '{APPS.get(p.get('app', ''), (p.get('app'),))[0]}'",
            "open_file": lambda: f"Open the file '{p.get('path')}' with its default program",
            "open_folder": lambda: f"Open the folder '{p.get('path')}' in File Explorer",
            "list_directory": lambda: f"List the contents of '{p.get('path')}'",
            "search_files": lambda: f"Search for files matching '{p.get('query')}' in "
                                    f"{p.get('root') or 'your personal folders'}",
            "organize_folder": lambda: f"Organize the files in '{p.get('path')}' into sub-folders by type "
                                       "(files are moved, never deleted)",
            "undo_organize": lambda: "Undo the last folder organization",
            "open_website": lambda: f"Open the website {p.get('url')} in your browser"
                                    + (f" - WARNING: {p['risk']}" if p.get("risk") else ""),
            "web_search": lambda: f"Search the web for '{p.get('query')}' (the search words are sent to Google)",
            "take_note": lambda: f"Save a note in Documents\\{NOTES_FOLDER}: \"{str(p.get('text', ''))[:80]}\"",
            "lock_screen": lambda: "Lock this PC (you will need your password or PIN to sign back in)",
        }.get(self.action, lambda: self.action)()


@dataclass(frozen=True)
class ActionResult:
    action: str
    success: bool
    message: str
    data: Any = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))


@dataclass(frozen=True)
class ActionSpec:
    name: str
    risk: str  # "read" | "open" | "modify"


ACTIONS = {s.name: s for s in (
    ActionSpec("list_directory", "read"),
    ActionSpec("search_files", "read"),
    ActionSpec("open_app", "open"),
    ActionSpec("open_file", "open"),
    ActionSpec("open_folder", "open"),
    ActionSpec("organize_folder", "modify"),
    ActionSpec("undo_organize", "modify"),
    ActionSpec("open_website", "open"),
    ActionSpec("web_search", "open"),
    ActionSpec("take_note", "modify"),
    ActionSpec("lock_screen", "open"),
)}


class DesktopActions:
    """Executes allowlisted desktop actions under governance."""

    def __init__(self, policy, audit, *, roots: list[Path] | None = None, undo_dir: Path | None = None,
                 launcher: Callable[[list[str]], Any] | None = None,
                 opener: Callable[[str], None] | None = None,
                 browser: Callable[[str], Any] | None = None,
                 url_checker: Callable[[str], Any] | None = None,
                 locker: Callable[[], Any] | None = None) -> None:
        self._policy, self._audit = policy, audit
        self.roots = [r.resolve() for r in (roots if roots is not None else default_roots())]
        self._undo_dir = undo_dir or Path("data") / "automation_undo"
        self._launch = launcher or (lambda argv: subprocess.Popen(argv, shell=False, close_fds=True))
        self._open = opener or getattr(os, "startfile", None)
        self._browse = browser or (lambda url: webbrowser.open(url, new=2))
        self._check_url = url_checker
        self._lock_pc = locker or _lock_workstation
        self.history: list[ActionResult] = []

    # -- path sandbox ---------------------------------------------------
    def resolve_folder_name(self, text: str) -> Path:
        key = text.strip().lower().rstrip("/\\")
        if key in FOLDER_NAMES:
            wanted = FOLDER_NAMES[key].lower()
            for root in self.roots:
                if root.name.lower() == wanted:
                    return root
        return self.validate_path(text)

    def validate_path(self, raw: str | Path, *, must_exist: bool = True) -> Path:
        if not str(raw).strip():
            raise ActionError("A path is required")
        candidate = Path(os.path.expandvars(str(raw).strip().strip('"'))).expanduser()
        if not candidate.is_absolute():
            raise ActionError("Please give a full path (e.g. C:\\Users\\you\\Documents\\file.pdf) or a folder name "
                              "like 'Downloads'")
        try:
            resolved = candidate.resolve(strict=must_exist)
        except (FileNotFoundError, OSError) as exc:
            raise ActionError(f"Path not found: {candidate}") from exc
        for root in self.roots:
            if resolved == root or root in resolved.parents:
                return resolved
        allowed = ", ".join(str(r) for r in self.roots) or "(none configured)"
        raise ActionError(f"Access outside your personal folders is not allowed. Allowed: {allowed}")

    # -- governance -------------------------------------------------------
    def run(self, request: ActionRequest, confirm: Callable[[ActionRequest], bool]) -> ActionResult:
        spec = ACTIONS.get(request.action)
        if spec is None:
            result = ActionResult(request.action, False, "This action is not supported.")
            self._audit.record_event("automation", "unsupported_action", PermissionDecision.DENIED,
                                     actor="user", reason="Request for a non-allowlisted action")
            return self._remember(result)
        try:
            request = self._prevalidate(request) or request
        except ActionError as exc:
            self._audit.record_event("automation", request.action, PermissionDecision.DENIED, actor="user",
                                     reason=f"Validation failed: {type(exc).__name__}")
            return self._remember(ActionResult(request.action, False, str(exc)))
        if spec.risk == "read":
            check = self._policy.evaluate("documents", "read", actor="user", target=f"action:{request.action}")
            if check.decision != PermissionDecision.ALLOWED:
                return self._remember(ActionResult(request.action, False, f"Not permitted: {check.reason}"))
        else:
            check = self._policy.evaluate("automation", request.action, actor="user", target=f"action:{request.action}")
            if check.decision == PermissionDecision.DENIED:
                return self._remember(ActionResult(request.action, False, f"Not permitted: {check.reason}"))
            approved = False
            try:
                approved = bool(confirm(request))
            except Exception:  # noqa: BLE001 - a broken dialog must never mean "yes"
                approved = False
            self._audit.record_event("automation", request.action,
                                     PermissionDecision.ALLOWED if approved else PermissionDecision.DENIED,
                                     actor="user", target=f"action:{request.action}",
                                     reason="Confirmed by the user" if approved else "Declined by the user")
            if not approved:
                return self._remember(ActionResult(request.action, False, "Cancelled - nothing was changed."))
        try:
            result = getattr(self, f"_do_{request.action}")(**request.params)
        except ActionError as exc:
            result = ActionResult(request.action, False, str(exc))
        except OSError as exc:
            result = ActionResult(request.action, False, f"The operation failed: {exc.strerror or exc}")
        return self._remember(result)

    def _remember(self, result: ActionResult) -> ActionResult:
        self.history.append(result)
        del self.history[:-200]
        return result

    def _prevalidate(self, req: ActionRequest) -> ActionRequest | None:
        p = req.params
        if req.action == "open_website":
            url = normalize_url(p.get("url", ""))
            risk = ""
            if self._check_url is not None:
                verdict = self._check_url(url)
                cls = getattr(verdict, "classification", "")
                if cls.startswith("High"):
                    raise ActionError(f"I won't open {url}: the URL guardian rated it '{cls}'. "
                                      "Ask me 'is <link> safe?' to see why.")
                if cls.startswith("Suspicious") or cls.startswith("Unable"):
                    risk = f"URL guardian: {cls}"
            return replace(req, params={"url": url, **({"risk": risk} if risk else {})})
        if req.action == "web_search":
            query = " ".join(str(p.get("query", "")).split())
            if not query or len(query) > 200:
                raise ActionError("Please give search words (up to 200 characters)")
            return replace(req, params={"query": query})
        if req.action == "take_note":
            text = str(p.get("text", "")).strip()
            if not text or len(text) > MAX_NOTE:
                raise ActionError(f"A note must be 1-{MAX_NOTE} characters")
            self._notes_dir()
            return None
        if req.action == "lock_screen":
            return None
        if req.action == "open_app":
            if p.get("app") not in APPS:
                raise ActionError(f"'{p.get('app')}' is not an approved application. Approved: "
                                  + ", ".join(sorted(APPS)))
        elif req.action in ("open_file",):
            path = self.validate_path(p.get("path", ""))
            if not path.is_file():
                raise ActionError("That is not a file")
            if path.suffix.lower() in BLOCKED_OPEN_EXTENSIONS:
                raise ActionError(f"Opening '{path.suffix}' files is blocked for safety (they can run programs).")
        elif req.action in ("open_folder", "list_directory", "organize_folder"):
            if not self.validate_path(p.get("path", "")).is_dir():
                raise ActionError("That is not a folder")
        elif req.action == "search_files":
            if not str(p.get("query", "")).strip():
                raise ActionError("Please say what to search for")
            if p.get("root"):
                self.validate_path(p["root"])

    def _notes_dir(self) -> Path:
        docs = next((r for r in self.roots if r.name.lower() == "documents"), None)
        if docs is None:
            raise ActionError("Your Documents folder is not available for notes")
        return docs / NOTES_FOLDER

    # -- actions ----------------------------------------------------------
    def _do_open_website(self, url: str, risk: str = "") -> ActionResult:
        self._browse(normalize_url(url))
        return ActionResult("open_website", True, f"Opened {url} in your browser.")

    def _do_web_search(self, query: str) -> ActionResult:
        self._browse(SEARCH_URL + quote_plus(query))
        return ActionResult("web_search", True, f"Searching the web for '{query}'.")

    def _do_take_note(self, text: str) -> ActionResult:
        folder = self._notes_dir()
        folder.mkdir(exist_ok=True)
        self.validate_path(folder)
        note = folder / f"notes-{datetime.now().strftime('%Y-%m-%d')}.txt"
        with open(note, "a", encoding="utf-8") as fh:  # append only - never overwrites
            fh.write(f"[{datetime.now().strftime('%H:%M')}] {text.strip()}\n")
        return ActionResult("take_note", True, f"Saved your note to {note}.")

    def _do_lock_screen(self) -> ActionResult:
        self._lock_pc()
        return ActionResult("lock_screen", True, "Locking the PC.")

    def _do_open_app(self, app: str) -> ActionResult:
        name, argv = APPS[app]
        self._launch(list(argv))
        return ActionResult("open_app", True, f"Opened {name}.")

    def _do_open_file(self, path: str) -> ActionResult:
        target = self.validate_path(path)
        if self._open is None:
            raise ActionError("Opening files is only supported on Windows")
        self._open(str(target))
        return ActionResult("open_file", True, f"Opened {target.name}.")

    def _do_open_folder(self, path: str) -> ActionResult:
        target = self.validate_path(path)
        self._launch(["explorer.exe", str(target)])
        return ActionResult("open_folder", True, f"Opened {target} in File Explorer.")

    def _do_list_directory(self, path: str) -> ActionResult:
        target = self.validate_path(path)
        entries = []
        for entry in sorted(target.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))[:MAX_LIST]:
            try:
                st = entry.stat()
            except OSError:
                continue
            entries.append({"name": entry.name, "is_dir": entry.is_dir(), "size": 0 if entry.is_dir() else st.st_size,
                            "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes"),
                            "path": str(entry)})
        folders = sum(e["is_dir"] for e in entries)
        return ActionResult("list_directory", True,
                            f"{target} contains {folders} folders and {len(entries) - folders} files"
                            + (" (first 500 shown)" if len(entries) >= MAX_LIST else "") + ".", entries)

    def _do_search_files(self, query: str, root: str | None = None, max_results: int = 50) -> ActionResult:
        needle = str(query).strip().lower()
        roots = [self.validate_path(root)] if root else self.roots
        limit = max(1, min(int(max_results), MAX_SEARCH_RESULTS))
        deadline = time.monotonic() + SEARCH_TIME_BUDGET
        hits: list[dict] = []
        timed_out = False
        for base in roots:
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames if not d.startswith((".", "$")) and d.lower() not in
                               ("node_modules", "appdata", "__pycache__", ".venv")]
                if len(Path(dirpath).relative_to(base).parts) > 8:
                    dirnames[:] = []
                for name in filenames + dirnames:
                    if needle in name.lower():
                        full = Path(dirpath) / name
                        hits.append({"name": name, "path": str(full), "is_dir": full.is_dir()})
                        if len(hits) >= limit:
                            break
                if len(hits) >= limit or time.monotonic() > deadline:
                    timed_out = time.monotonic() > deadline
                    break
            if len(hits) >= limit or timed_out:
                break
        msg = f"Found {len(hits)} match{'es' if len(hits) != 1 else ''} for '{query}'"
        msg += " (stopped early - narrow the search for more)." if timed_out or len(hits) >= limit else "."
        return ActionResult("search_files", True, msg, hits)

    def plan_organize(self, path: str) -> list[tuple[Path, Path]]:
        """Preview of moves (source, destination) without changing anything."""
        folder = self.validate_path(path)
        moves, taken = [], set()
        for entry in sorted(folder.iterdir()):
            if not entry.is_file() or entry.name.startswith((".", "~$")) or entry.is_symlink():
                continue
            ext = entry.suffix.lower()
            category = next((c for c, exts in ORGANIZE_CATEGORIES.items() if ext in exts), "Other")
            dest_dir = folder / category
            dest = dest_dir / entry.name
            n = 1
            while dest.exists() or dest in taken:
                dest = dest_dir / f"{entry.stem} ({n}){entry.suffix}"
                n += 1
            taken.add(dest)
            moves.append((entry, dest))
        return moves

    def _do_organize_folder(self, path: str) -> ActionResult:
        moves = self.plan_organize(path)
        if not moves:
            return ActionResult("organize_folder", True, "There are no loose files to organize.")
        self._undo_dir.mkdir(parents=True, exist_ok=True)
        done: list[dict] = []
        log = self._undo_dir / f"organize_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json"
        try:
            for src, dest in moves:
                dest.parent.mkdir(exist_ok=True)
                if dest.exists():  # never overwrite, even if something appeared meanwhile
                    continue
                shutil.move(str(src), str(dest))
                done.append({"from": str(src), "to": str(dest)})
        finally:
            log.write_text(json.dumps({"folder": str(self.validate_path(path)), "moves": done}, indent=1),
                           encoding="utf-8")
        counts: dict[str, int] = {}
        for m in done:
            counts[Path(m["to"]).parent.name] = counts.get(Path(m["to"]).parent.name, 0) + 1
        detail = ", ".join(f"{n} to {c}" for c, n in sorted(counts.items()))
        return ActionResult("organize_folder", True, f"Moved {len(done)} files ({detail}). Say 'undo organize' to "
                            "put them back.", done)

    def _do_undo_organize(self) -> ActionResult:
        logs = sorted(self._undo_dir.glob("organize_*.json")) if self._undo_dir.is_dir() else []
        if not logs:
            return ActionResult("undo_organize", False, "There is nothing to undo.")
        log = logs[-1]
        data = json.loads(log.read_text(encoding="utf-8"))
        restored = 0
        for m in reversed(data.get("moves", [])):
            src, dest = Path(m["to"]), Path(m["from"])
            self.validate_path(src)
            self.validate_path(dest.parent)
            if src.is_file() and not dest.exists():
                shutil.move(str(src), str(dest))
                restored += 1
        for folder in {Path(m["to"]).parent for m in data.get("moves", [])}:
            try:
                folder.rmdir()  # only removes folders that are now empty
            except OSError:
                pass
        log.rename(log.with_suffix(".undone"))
        return ActionResult("undo_organize", True, f"Restored {restored} files to their original place.")


def normalize_url(raw: str) -> str:
    """Return an http(s) URL or raise ActionError (no other schemes are ever opened)."""
    url = str(raw or "").strip().strip("<>\"'")
    if not url or any(c.isspace() for c in url) or len(url) > 2000:
        raise ActionError("That doesn't look like a web address")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname or "." not in parts.hostname:
        raise ActionError("Only http(s) web addresses can be opened")
    return url


def _lock_workstation() -> None:
    import ctypes
    if not ctypes.windll.user32.LockWorkStation():  # type: ignore[attr-defined]
        raise ActionError("Windows refused to lock the workstation")
