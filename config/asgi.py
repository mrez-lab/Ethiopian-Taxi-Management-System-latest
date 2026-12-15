"""ASGI config for ETTMS (HTTP + Django Channels WebSocket live tracking)."""
from __future__ import annotations

import os

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import AllowedHostsOriginValidator
from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django_asgi_app = get_asgi_application()

from apps.accounts.ws_auth import TokenAuthMiddleware  # noqa: E402
from apps.trips.routing import websocket_urlpatterns  # noqa: E402


class OptionalOriginAllowedHostsValidator:
    """
    Validate Origin against ALLOWED_HOSTS whenever a browser sends an Origin header,
    while allowing non-browser API/mobile clients that omit Origin and authenticate by token.
    """

    def __init__(self, inner):
        self.inner = inner
        self.origin_validator = AllowedHostsOriginValidator(inner)

    async def __call__(self, scope, receive, send):
        has_origin = any(k.lower() == b"origin" for k, _ in scope.get("headers", []))
        if has_origin:
            return await self.origin_validator(scope, receive, send)
        return await self.inner(scope, receive, send)


application = ProtocolTypeRouter(
    {
        "http": django_asgi_app,
        "websocket": OptionalOriginAllowedHostsValidator(TokenAuthMiddleware(URLRouter(websocket_urlpatterns))),
    }
)
