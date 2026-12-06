"""Initial permission policy evaluation foundation for KAREN.

Evaluates requested actions against Day 2 governance rules and records every
decision in the audit trail. Does not execute desktop or OS actions.
"""

from __future__ import annotations

from dataclasses import dataclass

from karen.governance.audit import (
    AuditEvent,
    AuditLogger,
    validate_category,
)


class PermissionDecision:
    """Canonical permission decision values."""

    ALLOWED = "allowed"
    DENIED = "denied"
    PENDING_CONFIRMATION = "pending_confirmation"


@dataclass(frozen=True, slots=True)
class PermissionCheckResult:
    """Result of evaluating a requested action against governance rules."""

    category: str
    action: str
    decision: str
    reason: str
    audit_event: AuditEvent


_DENIED_RULES: dict[tuple[str, str], str] = {
    ("config", "expose_credentials"): "Credential exposure is blocked by security policy.",
    ("security", "export_secrets"): "Secret export is blocked by security policy.",
    ("system", "disable_audit"): "Disabling audit logging is prohibited.",
}

_CONFIRMATION_CATEGORIES = frozenset({"automation"})

_CONFIRMATION_ACTIONS: dict[tuple[str, str], str] = {
    ("memory", "purge_all"): "Bulk memory deletion requires explicit user confirmation.",
    ("security", "remediate"): "Security remediation requires explicit user confirmation.",
    ("system", "execute_command"): "System command execution requires explicit user confirmation.",
}

_ALLOWED_ACTIONS: dict[tuple[str, str], str] = {
    ("ai", "generate"): "Text generation with the configured local AI model is permitted.",
    ("config", "read"): "Configuration inspection is permitted.",
    ("documents", "read"): "Read-only document inspection is permitted.",
    ("memory", "create_conversation"): "Conversation creation is permitted.",
    ("memory", "delete_conversation"): "Deleting a single conversation is permitted.",
    ("memory", "read"): "Conversation history retrieval is permitted.",
    ("memory", "rename_conversation"): "Renaming a single conversation is permitted.",
    ("memory", "save_message"): "Persisting conversation messages is permitted.",
    ("productivity", "read"): "Read-only productivity access is permitted.",
    ("productivity", "write"): "Managing the user's own tasks and reminders is permitted.",
    ("security", "analyze_url"): "Offline URL risk analysis (the URL is never visited) is permitted.",
    ("documents", "extract"): "Reading a document the user selected is permitted.",
    ("security", "scan_readonly"): "Read-only security inspection is permitted.",
    ("system", "initialize_database"): "Database schema initialization is permitted.",
    ("voice", "record_audio"): "Push-to-talk recording started explicitly by the user is permitted.",
    ("voice", "transcribe"): "Offline transcription of the user's own recording is permitted.",
    ("voice", "speak"): "Speaking assistant replies aloud is permitted.",
}


class PermissionPolicy:
    """Declarative permission evaluator that logs decisions without executing actions."""

    def __init__(self, audit_logger: AuditLogger) -> None:
        self._audit_logger = audit_logger

    def evaluate(
        self,
        category: str,
        action: str,
        *,
        actor: str = "assistant",
        target: str | None = None,
        reason: str | None = None,
    ) -> PermissionCheckResult:
        """Determine permission decision for (category, action) and record an audit event."""
        norm_category = validate_category(category)
        if not isinstance(action, str) or not action.strip():
            raise ValueError("action must not be empty")
        norm_action = action.strip()
        key = (norm_category, norm_action)

        if key in _DENIED_RULES:
            decision = PermissionDecision.DENIED
            default_reason = _DENIED_RULES[key]
        elif norm_category in _CONFIRMATION_CATEGORIES:
            decision = PermissionDecision.PENDING_CONFIRMATION
            default_reason = (
                "Desktop automation is gated by confirmation policy and not yet active."
            )
        elif key in _CONFIRMATION_ACTIONS:
            decision = PermissionDecision.PENDING_CONFIRMATION
            default_reason = _CONFIRMATION_ACTIONS[key]
        elif key in _ALLOWED_ACTIONS:
            decision = PermissionDecision.ALLOWED
            default_reason = _ALLOWED_ACTIONS[key]
        else:
            decision = PermissionDecision.PENDING_CONFIRMATION
            default_reason = "Unregistered action requires explicit user confirmation."

        recorded_reason = reason if reason is not None else default_reason
        event = self._audit_logger.record_event(
            norm_category,
            norm_action,
            decision,
            actor=actor,
            target=target,
            reason=recorded_reason,
        )

        return PermissionCheckResult(
            category=norm_category,
            action=norm_action,
            decision=decision,
            reason=event.reason or default_reason,
            audit_event=event,
        )
