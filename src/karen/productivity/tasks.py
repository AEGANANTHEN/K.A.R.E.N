"""Tasks, reminders, natural time parsing and the daily briefing.

Storage uses the existing SQLite database (schema V3: ``tasks``, ``reminders``).
All timestamps are stored as UTC ISO-8601; parsing/display use local time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from karen.memory.database import DatabaseManager

PRIORITIES = ("low", "normal", "high")
MAX_TITLE = 200
MAX_NOTES = 2000


class ProductivityError(ValueError):
    """Invalid task/reminder input or missing record."""


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()  # naive = local time
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _clean(text: object, field: str, limit: int, *, required: bool = True) -> str:
    if not isinstance(text, str):
        raise ProductivityError(f"{field} must be text")
    cleaned = " ".join(text.split()) if field != "notes" else text.strip()
    cleaned = "".join(c for c in cleaned if c == "\n" or c >= " ")
    if required and not cleaned:
        raise ProductivityError(f"{field} must not be empty")
    if len(cleaned) > limit:
        raise ProductivityError(f"{field} must be at most {limit} characters")
    return cleaned


@dataclass(frozen=True, slots=True)
class Task:
    id: int
    title: str
    notes: str
    priority: str
    status: str
    due_at: datetime | None
    created_at: datetime
    completed_at: datetime | None

    @property
    def is_overdue(self) -> bool:
        return self.status == "open" and self.due_at is not None and self.due_at < _now_utc()


@dataclass(frozen=True, slots=True)
class Reminder:
    id: int
    message: str
    remind_at: datetime
    task_id: int | None
    status: str
    fired_at: datetime | None


def _task(row) -> Task:
    return Task(int(row["id"]), row["title"], row["notes"], row["priority"], row["status"],
                _parse_iso(row["due_at"]), _parse_iso(row["created_at"]), _parse_iso(row["completed_at"]))


def _reminder(row) -> Reminder:
    return Reminder(int(row["id"]), row["message"], _parse_iso(row["remind_at"]),
                    row["task_id"], row["status"], _parse_iso(row["fired_at"]))


class TaskStore:
    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def add(self, title: str, *, notes: str = "", priority: str = "normal", due_at: datetime | None = None) -> Task:
        title = _clean(title, "title", MAX_TITLE)
        notes = _clean(notes, "notes", MAX_NOTES, required=False)
        if priority not in PRIORITIES:
            raise ProductivityError(f"priority must be one of {', '.join(PRIORITIES)}")
        now = _iso(_now_utc())
        with self._db.session() as conn:
            cur = conn.execute(
                "INSERT INTO tasks (title, notes, priority, status, due_at, created_at, updated_at) "
                "VALUES (?, ?, ?, 'open', ?, ?, ?)", (title, notes, priority, _iso(due_at), now, now))
            task_id = int(cur.lastrowid)
        return self.get(task_id)

    def get(self, task_id: int) -> Task:
        with self._db.session() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (int(task_id),)).fetchone()
        if row is None:
            raise ProductivityError(f"Task {task_id} does not exist")
        return _task(row)

    def list(self, status: str | None = None) -> list[Task]:
        sql = "SELECT * FROM tasks"
        args: tuple = ()
        if status is not None:
            if status not in ("open", "done"):
                raise ProductivityError("status must be 'open' or 'done'")
            sql += " WHERE status = ?"
            args = (status,)
        sql += (" ORDER BY status = 'done', CASE priority WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END,"
                " due_at IS NULL, due_at, id")
        with self._db.session() as conn:
            return [_task(r) for r in conn.execute(sql, args).fetchall()]

    def update(self, task_id: int, *, title: str | None = None, notes: str | None = None,
               priority: str | None = None, due_at: datetime | None | str = "keep") -> Task:
        current = self.get(task_id)
        new_title = _clean(title, "title", MAX_TITLE) if title is not None else current.title
        new_notes = _clean(notes, "notes", MAX_NOTES, required=False) if notes is not None else current.notes
        new_priority = priority if priority is not None else current.priority
        if new_priority not in PRIORITIES:
            raise ProductivityError(f"priority must be one of {', '.join(PRIORITIES)}")
        new_due = current.due_at if due_at == "keep" else due_at
        with self._db.session() as conn:
            conn.execute("UPDATE tasks SET title = ?, notes = ?, priority = ?, due_at = ?, updated_at = ? WHERE id = ?",
                         (new_title, new_notes, new_priority, _iso(new_due), _iso(_now_utc()), current.id))
        return self.get(current.id)

    def set_done(self, task_id: int, done: bool = True) -> Task:
        current = self.get(task_id)
        now = _iso(_now_utc())
        with self._db.session() as conn:
            conn.execute("UPDATE tasks SET status = ?, completed_at = ?, updated_at = ? WHERE id = ?",
                         ("done" if done else "open", now if done else None, now, current.id))
        return self.get(current.id)

    def delete(self, task_id: int) -> None:
        with self._db.session() as conn:
            if conn.execute("DELETE FROM tasks WHERE id = ?", (int(task_id),)).rowcount == 0:
                raise ProductivityError(f"Task {task_id} does not exist")


class ReminderStore:
    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def add(self, message: str, remind_at: datetime, *, task_id: int | None = None) -> Reminder:
        message = _clean(message, "message", MAX_TITLE)
        if not isinstance(remind_at, datetime):
            raise ProductivityError("remind_at must be a datetime")
        now = _iso(_now_utc())
        with self._db.session() as conn:
            cur = conn.execute(
                "INSERT INTO reminders (message, remind_at, task_id, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
                (message, _iso(remind_at), task_id, now))
            rid = int(cur.lastrowid)
        return self.get(rid)

    def get(self, reminder_id: int) -> Reminder:
        with self._db.session() as conn:
            row = conn.execute("SELECT * FROM reminders WHERE id = ?", (int(reminder_id),)).fetchone()
        if row is None:
            raise ProductivityError(f"Reminder {reminder_id} does not exist")
        return _reminder(row)

    def list(self, *, include_done: bool = False) -> list[Reminder]:
        sql = "SELECT * FROM reminders" + ("" if include_done else " WHERE status = 'pending'") + " ORDER BY remind_at, id"
        with self._db.session() as conn:
            return [_reminder(r) for r in conn.execute(sql).fetchall()]

    def due(self, now: datetime | None = None) -> list[Reminder]:
        """Pending reminders whose time has come (oldest first)."""
        with self._db.session() as conn:
            rows = conn.execute("SELECT * FROM reminders WHERE status = 'pending' AND remind_at <= ? "
                                "ORDER BY remind_at, id", (_iso(now or _now_utc()),)).fetchall()
        return [_reminder(r) for r in rows]

    def mark_fired(self, reminder_id: int) -> None:
        with self._db.session() as conn:
            conn.execute("UPDATE reminders SET status = 'fired', fired_at = ? WHERE id = ? AND status = 'pending'",
                         (_iso(_now_utc()), int(reminder_id)))

    def snooze(self, reminder_id: int, minutes: int = 10) -> Reminder:
        if not 1 <= minutes <= 24 * 60:
            raise ProductivityError("snooze must be between 1 minute and 24 hours")
        with self._db.session() as conn:
            conn.execute("UPDATE reminders SET status = 'pending', remind_at = ?, fired_at = NULL WHERE id = ?",
                         (_iso(_now_utc() + timedelta(minutes=minutes)), int(reminder_id)))
        return self.get(reminder_id)

    def delete(self, reminder_id: int) -> None:
        with self._db.session() as conn:
            if conn.execute("DELETE FROM reminders WHERE id = ?", (int(reminder_id),)).rowcount == 0:
                raise ProductivityError(f"Reminder {reminder_id} does not exist")


# ---------------------------------------------------------------------------
# Natural time parsing ("in 10 minutes", "tomorrow 9am", "at 17:30", ISO)
# ---------------------------------------------------------------------------

_UNITS = {"s": 1, "sec": 1, "second": 1, "m": 60, "min": 60, "minute": 60, "h": 3600, "hr": 3600,
          "hour": 3600, "d": 86400, "day": 86400}
_IN_RE = re.compile(r"^in\s+(\d+)\s*(s|sec|second|m|min|minute|h|hr|hour|d|day)s?$")
_CLOCK_RE = re.compile(r"^(?:(today|tomorrow)\s+)?(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$")


def parse_when(text: str, now: datetime | None = None) -> datetime:
    """Parse a reminder time into an aware local datetime. Raises ProductivityError."""
    now = (now or datetime.now()).astimezone()
    raw = " ".join(str(text).strip().lower().split())
    if not raw:
        raise ProductivityError("Please give a time, e.g. 'in 10 minutes' or 'tomorrow 9am'")
    m = _IN_RE.match(raw)
    if m:
        return now + timedelta(seconds=int(m.group(1)) * _UNITS[m.group(2)])
    m = _CLOCK_RE.match(raw)
    if m:
        day, hour, minute, ampm = m.group(1), int(m.group(2)), int(m.group(3) or 0), m.group(4)
        if ampm:
            if not 1 <= hour <= 12:
                raise ProductivityError("Hour must be 1-12 with am/pm")
            hour = hour % 12 + (12 if ampm == "pm" else 0)
        if hour > 23 or minute > 59:
            raise ProductivityError("Invalid time of day")
        when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day == "tomorrow":
            when += timedelta(days=1)
        elif day is None and when <= now:
            when += timedelta(days=1)  # "at 9am" means the next 9am
        return when
    try:
        when = datetime.fromisoformat(raw.replace(" ", "T") if "T" not in raw and ":" in raw else raw)
    except ValueError as exc:
        raise ProductivityError(
            f"Could not understand the time {text!r}. Try 'in 10 minutes', 'at 17:30', 'tomorrow 9am' "
            "or '2026-12-31 09:00'.") from exc
    return when if when.tzinfo else when.astimezone()


# ---------------------------------------------------------------------------
# Daily briefing
# ---------------------------------------------------------------------------

def daily_briefing(tasks: TaskStore, reminders: ReminderStore, *, name: str = "KAREN",
                   now: datetime | None = None) -> str:
    """Plain-text summary of today's tasks and upcoming reminders (no AI needed)."""
    now = (now or datetime.now()).astimezone()
    greeting = "Good morning" if now.hour < 12 else "Good afternoon" if now.hour < 18 else "Good evening"
    open_tasks = tasks.list("open")
    end_of_day = now.replace(hour=23, minute=59, second=59)
    overdue = [t for t in open_tasks if t.due_at and t.due_at < now]
    today = [t for t in open_tasks if t.due_at and now <= t.due_at <= end_of_day]
    high = [t for t in open_tasks if t.priority == "high" and t not in overdue and t not in today]
    upcoming = [r for r in reminders.list() if r.remind_at <= now + timedelta(hours=24)]

    def when(dt: datetime) -> str:
        local = dt.astimezone()
        return local.strftime("%H:%M") if local.date() == now.date() else local.strftime("%a %d %b %H:%M")

    lines = [f"{greeting}! Here is your briefing for {now.strftime('%A, %d %B %Y')}.",
             f"You have {len(open_tasks)} open task{'s' if len(open_tasks) != 1 else ''}."]
    if overdue:
        lines.append("Overdue: " + "; ".join(f"{t.title} (was due {when(t.due_at)})" for t in overdue[:5]) + ".")
    if today:
        lines.append("Due today: " + "; ".join(f"{t.title} at {when(t.due_at)}" for t in today[:5]) + ".")
    if high:
        lines.append("High priority: " + "; ".join(t.title for t in high[:5]) + ".")
    if upcoming:
        lines.append("Reminders in the next 24 hours: "
                     + "; ".join(f"{r.message} at {when(r.remind_at)}" for r in upcoming[:5]) + ".")
    if not (overdue or today or high or upcoming):
        lines.append("Nothing urgent is scheduled. Have a productive day!")
    return " ".join(lines)
