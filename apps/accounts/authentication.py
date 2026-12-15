"""Custom DRF authentication classes for ETTMS."""
from __future__ import annotations

from rest_framework.authentication import SessionAuthentication


class TokenAwareSessionAuthentication(SessionAuthentication):
    """Skip session CSRF enforcement when a DRF Token Authorization header is used."""

    def authenticate(self, request):
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if auth_header.startswith("Token "):
            return None
        return super().authenticate(request)
