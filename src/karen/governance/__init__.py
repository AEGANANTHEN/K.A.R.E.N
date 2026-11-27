"""Permissions, safety policies, and audit logging module for KAREN.

Provides structured SQLite-backed audit trail recording with secret redaction
and declarative permission policy evaluation (no desktop execution).
"""

from karen.governance.audit import (
    VALID_CATEGORIES,
    VALID_DECISIONS,
    AuditEvent,
    AuditLogger,
    sanitize_audit_text,
)
from karen.governance.permissions import (
    PermissionCheckResult,
    PermissionDecision,
    PermissionPolicy,
)

__all__ = [
    "AuditEvent",
    "AuditLogger",
    "PermissionCheckResult",
    "PermissionDecision",
    "PermissionPolicy",
    "VALID_CATEGORIES",
    "VALID_DECISIONS",
    "sanitize_audit_text",
]
