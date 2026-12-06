"""Productivity: tasks, reminders and daily briefings (final sprint).

``ProductivityService`` is the governed entry point used by the session, CLI
and GUI: every change is permission-checked (``productivity.write``) and
audited with ids only (never task titles or reminder text).
"""

from __future__ import annotations

from datetime import datetime

from karen.governance.permissions import PermissionDecision, PermissionPolicy
from karen.memory.database import DatabaseManager
from karen.productivity.tasks import (
    PRIORITIES,
    ProductivityError,
    Reminder,
    ReminderStore,
    Task,
    TaskStore,
    daily_briefing,
    parse_when,
)


class ProductivityService:
    def __init__(self, db: DatabaseManager, policy: PermissionPolicy) -> None:
        self.tasks = TaskStore(db)
        self.reminders = ReminderStore(db)
        self._policy = policy

    def _require(self, action: str, target: str) -> None:
        check = self._policy.evaluate("productivity", "write", actor="user", target=target,
                                      reason=f"{action} requested by the user")
        if check.decision != PermissionDecision.ALLOWED:
            raise ProductivityError(f"Permission {check.decision} for productivity.{action}")

    # tasks
    def add_task(self, title: str, **kw) -> Task:
        self._require("add_task", "tasks")
        return self.tasks.add(title, **kw)

    def update_task(self, task_id: int, **kw) -> Task:
        self._require("update_task", f"task:{task_id}")
        return self.tasks.update(task_id, **kw)

    def complete_task(self, task_id: int, done: bool = True) -> Task:
        self._require("complete_task", f"task:{task_id}")
        return self.tasks.set_done(task_id, done)

    def delete_task(self, task_id: int) -> None:
        self._require("delete_task", f"task:{task_id}")
        self.tasks.delete(task_id)

    def list_tasks(self, status: str | None = None) -> list[Task]:
        return self.tasks.list(status)

    # reminders
    def add_reminder(self, message: str, when: datetime | str, *, task_id: int | None = None) -> Reminder:
        self._require("add_reminder", "reminders")
        remind_at = parse_when(when) if isinstance(when, str) else when
        return self.reminders.add(message, remind_at, task_id=task_id)

    def delete_reminder(self, reminder_id: int) -> None:
        self._require("delete_reminder", f"reminder:{reminder_id}")
        self.reminders.delete(reminder_id)

    def snooze_reminder(self, reminder_id: int, minutes: int = 10) -> Reminder:
        self._require("snooze_reminder", f"reminder:{reminder_id}")
        return self.reminders.snooze(reminder_id, minutes)

    def pop_due_reminders(self, now: datetime | None = None) -> list[Reminder]:
        """Return due reminders and mark them fired (each fires exactly once)."""
        due = self.reminders.due(now)
        for r in due:
            self.reminders.mark_fired(r.id)
        return due

    def list_reminders(self, include_done: bool = False) -> list[Reminder]:
        return self.reminders.list(include_done=include_done)

    def briefing(self, name: str = "KAREN", now: datetime | None = None) -> str:
        return daily_briefing(self.tasks, self.reminders, name=name, now=now)


__all__ = ["PRIORITIES", "ProductivityError", "ProductivityService", "Reminder", "ReminderStore",
           "Task", "TaskStore", "daily_briefing", "parse_when"]
