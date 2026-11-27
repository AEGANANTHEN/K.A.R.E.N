"""Structured audit trail and sensitive-data redaction for KAREN governance."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re

from karen.memory.database import DatabaseManager

VALID_DECISIONS = ("allowed", "denied", "pending_confirmation")
VALID_CATEGORIES = (
    "system",
    "config",
    "memory",
    "ai",
    "voice",
    "ui",
    "automation",
    "security",
    "documents",
    "productivity",
)

_MAX_AUDIT_TEXT_LENGTH = 300

_SENSITIVE_KEY_VALUE_RE = re.compile(
    r"(?i)\b(api[_-]?key|apikey|password|passwd|pwd|secret|token|authorization|credential)\b"
    r"\s*([=:])\s*([^\s,;]+)"
)
_BEARER_TOKEN_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+=]+")
_KNOWN_SECRET_PREFIX_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{12,}|gh[pousr]_[A-Za-z0-9_]{12,}"
    r"|github_pat_[A-Za-z0-9_]{12,}|xox[baprs]-[A-Za-z0-9\-]{10,})\b"
)


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """Represents a single immutable governance audit record."""

    id: int
    timestamp: str
    category: str
    action: str
    decision: str
    actor: str
    target: str | None
    reason: str | None


def _utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _validate_non_empty_identifier(value: str, field_name: str) -> str:
    """Validate non-empty short identifiers such as action or actor."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must not be empty")
    return value.strip()


def validate_category(category: str) -> str:
    """Validate and normalize an action category."""
    if not isinstance(category, str):
        raise ValueError("category must be a string")
    normalized = category.strip().lower()
    if normalized not in VALID_CATEGORIES:
        allowed = ", ".join(VALID_CATEGORIES)
        raise ValueError(f"Invalid category {category!r}; expected one of: {allowed}")
    return normalized


def validate_decision(decision: str) -> str:
    """Validate and normalize a permission decision."""
    if not isinstance(decision, str):
        raise ValueError("decision must be a string")
    normalized = decision.strip().lower()
    if normalized not in VALID_DECISIONS:
        allowed = ", ".join(VALID_DECISIONS)
        raise ValueError(f"Invalid decision {decision!r}; expected one of: {allowed}")
    return normalized


def sanitize_audit_text(value: str | None) -> str | None:
    """Scrub secret patterns and bound length before persisting audit metadata."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Audit metadata text must be a string or None")

    cleaned = " ".join(value.split())
    if not cleaned:
        return None

    cleaned = _SENSITIVE_KEY_VALUE_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", cleaned)
    cleaned = _BEARER_TOKEN_RE.sub("Bearer [REDACTED]", cleaned)
    cleaned = _KNOWN_SECRET_PREFIX_RE.sub("[REDACTED]", cleaned)

    if len(cleaned) > _MAX_AUDIT_TEXT_LENGTH:
        cleaned = cleaned[: _MAX_AUDIT_TEXT_LENGTH - 3] + "..."
    return cleaned


class AuditLogger:
    """Persists and queries KAREN's governance audit trail in SQLite."""

    def __init__(
        self,
        db: DatabaseManager,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._logger = logger or logging.getLogger("karen.governance")

    @property
    def db(self) -> DatabaseManager:
        """Return the underlying DatabaseManager."""
        return self._db

    def record_event(
        self,
        category: str,
        action: str,
        decision: str,
        *,
        actor: str = "system",
        target: str | None = None,
        reason: str | None = None,
    ) -> AuditEvent:
        """Validate, sanitize, and record an audit event."""
        norm_category = validate_category(category)
        norm_action = _validate_non_empty_identifier(action, "action")
        norm_decision = validate_decision(decision)
        norm_actor = _validate_non_empty_identifier(actor, "actor")
        safe_target = sanitize_audit_text(target)
        safe_reason = sanitize_audit_text(reason)
        timestamp = _utc_now_iso()

        self._db.ensure_initialized()
        with self._db.session() as conn:
            cursor = conn.execute(
                """
                INSERT INTO audit_events (timestamp, category, action, decision, actor, target, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp,
                    norm_category,
                    norm_action,
                    norm_decision,
                    norm_actor,
                    safe_target,
                    safe_reason,
                ),
            )
            event_id = int(cursor.lastrowid)

        self._logger.info(
            "audit_event id=%d category=%s action=%s decision=%s actor=%s target=%s",
            event_id,
            norm_category,
            norm_action,
            norm_decision,
            norm_actor,
            safe_target or "-",
        )

        return AuditEvent(
            id=event_id,
            timestamp=timestamp,
            category=norm_category,
            action=norm_action,
            decision=norm_decision,
            actor=norm_actor,
            target=safe_target,
            reason=safe_reason,
        )

    def get_recent_events(
        self,
        limit: int = 50,
        *,
        category: str | None = None,
        decision: str | None = None,
    ) -> list[AuditEvent]:
        """Retrieve recent audit events ordered newest-first, with optional filters."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError(f"limit must be a positive integer, got {limit!r}")

        clauses: list[str] = []
        params: list[object] = []

        if category is not None:
            clauses.append("category = ?")
            params.append(validate_category(category))
        if decision is not None:
            clauses.append("decision = ?")
            params.append(validate_decision(decision))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)

        self._db.ensure_initialized()
        with self._db.session() as conn:
            rows = conn.execute(
                f"""
                SELECT id, timestamp, category, action, decision, actor, target, reason
                FROM audit_events
                {where_sql}
                ORDER BY id DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()

        return [
            AuditEvent(
                id=int(row["id"]),
                timestamp=str(row["timestamp"]),
                category=str(row["category"]),
                action=str(row["action"]),
                decision=str(row["decision"]),
                actor=str(row["actor"]),
                target=str(row["target"]) if row["target"] is not None else None,
                reason=str(row["reason"]) if row["reason"] is not None else None,
            )
            for row in rows
        ]

    def count_events(
        self,
        *,
        category: str | None = None,
        decision: str | None = None,
    ) -> int:
        """Count persisted audit events with optional category/decision filtering."""
        clauses: list[str] = []
        params: list[object] = []

        if category is not None:
            clauses.append("category = ?")
            params.append(validate_category(category))
        if decision is not None:
            clauses.append("decision = ?")
            params.append(validate_decision(decision))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        self._db.ensure_initialized()
        with self._db.session() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS total FROM audit_events {where_sql}",
                tuple(params),
            ).fetchone()
        return int(row["total"]) if row is not None else 0
