"""Custom DRF authentication classes for ETTMS."""
from __future__ import annotations

from rest_framework import authentication, exceptions
from rest_framework.authentication import SessionAuthentication

from apps.accounts.services import authenticate_raw_token


class ExpiringMultiDeviceTokenAuthentication(authentication.BaseAuthentication):
    """Authenticate `Authorization: Token <key>` using expiring hashed UserAuthToken (or legacy DRF Token)."""

    keyword = "Token"

    def authenticate(self, request):
        auth = authentication.get_authorization_header(request).split()
        if not auth or auth[0].lower() != self.keyword.lower().encode():
            return None
        if len(auth) != 2:
            raise exceptions.AuthenticationFailed("Invalid token header.")
        try:
            raw_key = auth[1].decode("utf-8")
        except UnicodeError as exc:
            raise exceptions.AuthenticationFailed("Invalid token encoding.") from exc
        user, token_obj = authenticate_raw_token(raw_key)
        if user is None:
            raise exceptions.AuthenticationFailed("Invalid or expired token.")
        return (user, token_obj)

    def authenticate_header(self, request):
        return self.keyword


class TokenAwareSessionAuthentication(SessionAuthentication):
    """Skip session CSRF enforcement when a DRF Token Authorization header is used."""

    def authenticate(self, request):
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if auth_header.startswith("Token "):
            return None
        return super().authenticate(request)
