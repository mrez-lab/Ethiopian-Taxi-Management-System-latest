"""Audit logging service with automatic redaction of sensitive keys."""
from __future__ import annotations

import re
from typing import Any

from apps.audit.middleware import get_current_client_ip
from apps.audit.models import AuditLog

REDACTED_TOKENS = {
    "password",
    "passwd",
    "token",
    "secret",
    "authorization",
    "cvv",
    "cvc",
    "pan",
    "pin",
}
REDACTED_SUBSTRINGS = (
    "api_key",
    "apikey",
    "card_number",
    "mobile_money_pin",
    "password",
    "passwd",
    "secret",
    "auth_token",
    "access_token",
    "refresh_token",
)


def _is_sensitive_key(key: str) -> bool:
    lower_key = str(key).lower()
    if any(sub in lower_key for sub in REDACTED_SUBSTRINGS):
        return True
    tokens = [t for t in re.split(r"[^a-z0-9]+", lower_key) if t]
    return any(tok in REDACTED_TOKENS for tok in tokens)


def sanitize_metadata(data: dict[str, Any] | None) -> dict[str, Any]:
    """Recursively redact sensitive keys before writing to AuditLog without false-matching 'company'."""
    if not data:
        return {}
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if _is_sensitive_key(key):
            cleaned[key] = "[REDACTED]"
        elif isinstance(value, dict):
            cleaned[key] = sanitize_metadata(value)
        elif isinstance(value, list):
            cleaned[key] = [
                sanitize_metadata(item) if isinstance(item, dict) else str(item) for item in value
            ]
        else:
            cleaned[key] = value if isinstance(value, (str, int, float, bool, type(None))) else str(value)
    return cleaned


def log_audit_event(
    *,
    action: str,
    target_model: str,
    target_id: Any,
    actor=None,
    company=None,
    before_data: dict[str, Any] | None = None,
    after_data: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Persist an append-only sanitized audit log entry."""
    return AuditLog.objects.create(
        company=company,
        actor=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        action=action,
        target_model=target_model,
        target_id=str(target_id),
        before_data=sanitize_metadata(before_data),
        after_data=sanitize_metadata(after_data),
        ip_address=ip_address if ip_address is not None else get_current_client_ip(),
    )
