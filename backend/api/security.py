"""Guards for the loopback API: bearer token, Host check (DNS rebinding) and Origin check."""

from __future__ import annotations

import hmac

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

ALLOWED_ORIGINS = {"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"}


class LocalGuard:
    def __init__(self, app: ASGIApp, token: str, extra_origins: set[str] | None = None):
        if len(token) < 32:
            raise ValueError("The API token must have at least 32 characters.")
        self.app, self._token = app, token.encode()
        self.origins = ALLOWED_ORIGINS | (extra_origins or set())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = headers.get("host", "").rsplit(":", 1)[0]
        origin = headers.get("origin")
        problem = None
        if host not in ("127.0.0.1", "localhost"):
            problem = (403, "Unexpected host.")
        elif origin and origin not in self.origins:
            problem = (403, "Unexpected origin.")
        elif scope["type"] != "http":
            problem = (403, "Not available.")
        elif scope["method"] != "OPTIONS":
            scheme, _, given = headers.get("authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not hmac.compare_digest(given.encode("latin-1", "replace"), self._token):
                problem = (401, "Missing or wrong token.")
        if problem:
            return await JSONResponse({"detail": problem[1]}, problem[0])(scope, receive, send)
        return await self.app(scope, receive, send)
