"""Shared-secret protection for the streamable-http transport.

Over stdio only the local client can talk to the server. Over HTTP anyone who can reach the
port can, so the server refuses to listen on anything but this computer unless
MCP_SHARED_SECRET is set to a real secret, and then every request must carry it.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

MIN_SECRET_LENGTH = 16
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
PLACEHOLDER = re.compile(
    r"change[-_ ]?me|changeme|your[-_ ]?(shared[-_ ]?)?secret|placeholder|example"
    r"|^(secret|password|test|default)$",
    re.I,
)

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def check_http_config(host: str, secret: str | None) -> str | None:
    """None when it is safe to start, otherwise the reason to refuse."""
    secret = (secret or "").strip()
    if secret:
        if len(secret) < MIN_SECRET_LENGTH:
            return f"MCP_SHARED_SECRET must be at least {MIN_SECRET_LENGTH} characters long"
        if PLACEHOLDER.search(secret):
            return "MCP_SHARED_SECRET is a placeholder value; set a real random secret"
        return None
    if host not in LOOPBACK_HOSTS:
        return (
            f"refusing to listen on {host} without MCP_SHARED_SECRET: anyone who can reach "
            "this port could use the server. Set MCP_SHARED_SECRET to a long random value, "
            "or use --host 127.0.0.1"
        )
    return None


def secrets_match(given: str, expected: str) -> bool:
    """Constant-time comparison (hashing first so the length is not revealed either)."""
    a = hashlib.sha256(given.encode()).digest()
    b = hashlib.sha256(expected.encode()).digest()
    return hmac.compare_digest(a, b)


def presented_secret(headers: list[tuple[bytes, bytes]]) -> str | None:
    """The secret from `Authorization: Bearer ...` or `X-MCP-Secret`; never from the URL."""
    for raw_name, raw_value in headers:
        name = raw_name.decode("latin-1").lower()
        value = raw_value.decode("latin-1").strip()
        if name == "authorization" and value[:7].lower() == "bearer ":
            return value[7:].strip()
        if name == "x-mcp-secret":
            return value
    return None


class RequireSharedSecret:
    """ASGI middleware: answer 401 to any HTTP request without the shared secret."""

    def __init__(self, app: ASGIApp, secret: str) -> None:
        if not secret:
            raise ValueError("a shared secret is required")
        self.app = app
        self.secret = secret

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            given = presented_secret(scope.get("headers") or [])
            if given is None or not secrets_match(given, self.secret):
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"www-authenticate", b"Bearer"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
        await self.app(scope, receive, send)
