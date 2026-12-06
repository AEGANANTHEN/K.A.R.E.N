"""Local command router: handles requests KAREN can do herself (tasks, reminders,
briefing, URL checks, desktop actions) before anything goes to the AI model.

Only the USER's words are routed. Model output is never parsed into commands.
Desktop actions still require confirmation through DesktopActions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from karen.automation import ActionRequest, parse_intent
from karen.productivity import ProductivityError
from karen.security import extract_urls


@dataclass(frozen=True)
class CommandReply:
    kind: str          # "action" | "url" | "task" | "reminder" | "briefing" | "error"
    text: str
    data: object = None


_REMIND_RE = re.compile(
    r"^(?:(?:hey |ok )?karen[,!]?\s+)?(?:please\s+)?remind me (?:to |about |that )?(?P<msg>.+?)\s+"
    r"(?P<when>in \d+\s*(?:s|sec|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?)|at \d{1,2}(?::\d{2})?\s*(?:am|pm)?"
    r"|(?:today|tomorrow)(?: at)? \d{1,2}(?::\d{2})?\s*(?:am|pm)?)\W*$", re.IGNORECASE)
_ADD_TASK_RE = re.compile(r"^(?:(?:hey |ok )?karen[,!]?\s+)?(?:please\s+)?(?:add|create|new)(?: a)? (?:task|to-?do)"
                          r"(?: to| for)?[:\s]+(?P<title>.+?)\W*$", re.IGNORECASE)
_LIST_TASKS_RE = re.compile(r"^(?:what are |show |list |what's on )?(?:me )?(?:my )?(?:open )?(?:tasks|to-?dos?|to-?do list)"
                            r"(?: list)?\??$", re.IGNORECASE)
_BRIEFING_RE = re.compile(r"^(?:(?:give me |what's |whats |show )?(?:my |the )?(?:daily )?briefing|what(?:'s| is) "
                          r"(?:on )?my (?:day|schedule)(?: today)?|plan for today)\W*$", re.IGNORECASE)
_TIME_RE = re.compile(r"^(?:(?:hey |ok )?karen[,!]?\s+)?(?:what(?:'s| is) the time|what time is it)(?: now)?\W*$",
                      re.IGNORECASE)
_DATE_RE = re.compile(r"^(?:(?:hey |ok )?karen[,!]?\s+)?what(?:'s| is) (?:the |today's )?(?:date|day)(?: today)?\W*$",
                      re.IGNORECASE)
_URL_INTENT_RE = re.compile(r"\b(safe|check|phish|scam|suspicious|legit|malicious|analy[sz]e|trust|fake|virus)", re.I)


def _format_action(result) -> str:
    lines = [("Done: " if result.success else "Not done: ") + result.message]
    if result.success and isinstance(result.data, list) and result.data and result.action in (
            "list_directory", "search_files"):
        for item in result.data[:15]:
            icon = "[folder]" if item.get("is_dir") else "-"
            lines.append(f"  {icon} {item.get('path') if result.action == 'search_files' else item.get('name')}")
        if len(result.data) > 15:
            lines.append(f"  ... and {len(result.data) - 15} more")
    return "\n".join(lines)


def route_command(app, text: str, confirm: Callable[[ActionRequest], bool]) -> CommandReply | None:
    """Return a reply if KAREN handled ``text`` locally, else None (send to the AI)."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return None
    low = raw.lower()

    if _TIME_RE.match(raw):
        from datetime import datetime
        return CommandReply("info", f"It's {datetime.now().strftime('%I:%M %p').lstrip('0')}.")
    if _DATE_RE.match(raw):
        from datetime import datetime
        return CommandReply("info", f"Today is {datetime.now().strftime('%A, %d %B %Y')}.")
    m = _REMIND_RE.match(raw)
    if m:
        try:
            r = app.productivity.add_reminder(m.group("msg"), m.group("when"))
        except ProductivityError as exc:
            return CommandReply("error", f"I couldn't set that reminder: {exc}")
        return CommandReply("reminder", f"Okay, I'll remind you to {r.message} at "
                                        f"{r.remind_at.astimezone().strftime('%H:%M on %a %d %b')}.", r)
    if re.match(r"^(?:(?:hey |ok )?karen[,!]?\s+)?(?:please\s+)?remind me\b", low):
        return CommandReply("error", "When should I remind you? For example: 'remind me to stretch in 30 minutes', "
                                     "'... at 5pm' or '... tomorrow 9am'.")
    m = _ADD_TASK_RE.match(raw)
    if m:
        try:
            t = app.productivity.add_task(m.group("title"))
        except ProductivityError as exc:
            return CommandReply("error", f"I couldn't add that task: {exc}")
        return CommandReply("task", f"Added task #{t.id}: {t.title}.", t)
    if _LIST_TASKS_RE.match(low):
        tasks = app.productivity.list_tasks("open")
        if not tasks:
            return CommandReply("task", "You have no open tasks.")
        lines = [f"You have {len(tasks)} open task{'s' if len(tasks) != 1 else ''}:"]
        for t in tasks[:15]:
            due = f" (due {t.due_at.astimezone().strftime('%a %d %b %H:%M')})" if t.due_at else ""
            lines.append(f"  #{t.id} [{t.priority}] {t.title}{due}")
        return CommandReply("task", "\n".join(lines), tasks)
    if _BRIEFING_RE.match(low):
        return CommandReply("briefing", app.productivity.briefing(app.config.assistant_name))

    urls = extract_urls(raw)
    if urls and (_URL_INTENT_RE.search(raw) or raw.strip() == urls[0]):
        parts = [app.guardian.analyze(u).summary() for u in urls[:3]]
        return CommandReply("url", "\n\n".join(parts))

    request = parse_intent(raw, resolve_folder=app.actions.resolve_folder_name)
    if request is not None:
        result = app.actions.run(request, confirm)
        return CommandReply("action", _format_action(result), result)
    return None
