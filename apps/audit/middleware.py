"""Middleware capturing client IP address in contextvars for automatic AuditLog recording."""
from __future__ import annotations

import ipaddress
from contextvars import ContextVar

from django.conf import settings

_current_ip: ContextVar[str | None] = ContextVar("ettms_audit_ip", default=None)


def get_current_client_ip() -> str | None:
    return _current_ip.get()


def _extract_client_ip(request) -> str | None:
    num_proxies = int(getattr(settings, "NUM_PROXIES", 0))
    remote_addr = (request.META.get("REMOTE_ADDR") or "").strip()
    candidate = remote_addr
    if num_proxies > 0:
        xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if xff:
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            if parts:
                idx = max(0, len(parts) - num_proxies)
                candidate = parts[idx]
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


class AuditRequestContextMiddleware:
    """Stores the validated client IP for the duration of an HTTP request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _current_ip.set(_extract_client_ip(request))
        try:
            return self.get_response(request)
        finally:
            _current_ip.reset(token)
