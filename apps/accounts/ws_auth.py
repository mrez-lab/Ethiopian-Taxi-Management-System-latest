"""Token authentication middleware for Django Channels WebSocket connections."""
from __future__ import annotations

from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from rest_framework.authtoken.models import Token


@database_sync_to_async
def _get_user_for_token(token_key: str):
    if not token_key:
        return AnonymousUser()
    try:
        token = Token.objects.select_related("user").get(key=token_key)
        return token.user if token.user.is_active else AnonymousUser()
    except Token.DoesNotExist:
        return AnonymousUser()


class TokenAuthMiddleware(BaseMiddleware):
    """
    Authenticate WebSocket connections via:
      1. Authorization: Token <key> header
      2. Sec-WebSocket-Protocol: ettms-auth, token.<key> (browser/mobile safe, avoids URL log leaks)
      3. ?token=<key> query param (disabled in production unless ALLOW_WS_QUERY_TOKEN=True)
    """

    async def __call__(self, scope, receive, send):
        token_key = ""
        selected_subprotocol = None

        for header_name, header_value in scope.get("headers", []):
            if header_name == b"authorization":
                raw = header_value.decode("utf-8", errors="ignore").strip()
                if raw.lower().startswith("token "):
                    token_key = raw[6:].strip()
                    break

        if not token_key:
            for proto in scope.get("subprotocols", []) or []:
                if proto == "ettms-auth":
                    selected_subprotocol = "ettms-auth"
                elif proto.startswith("token.") and len(proto) > 6:
                    token_key = proto[6:].strip()

        if not token_key and getattr(settings, "ALLOW_WS_QUERY_TOKEN", False):
            query_string = scope.get("query_string", b"").decode("utf-8", errors="ignore")
            if query_string:
                params = parse_qs(query_string)
                if "token" in params and params["token"]:
                    token_key = params["token"][0].strip()

        scope["user"] = await _get_user_for_token(token_key)
        scope["ws_subprotocol"] = selected_subprotocol
        return await super().__call__(scope, receive, send)
