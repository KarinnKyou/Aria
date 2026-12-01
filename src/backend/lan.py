"""Origin classification and token auth for LAN access.

Loopback origins pass unconditionally: the local console, SSE, audio and probes never
leave the machine, and demanding a token from them would only 401 the user's own
console. Non-loopback origins must carry `X-Aria-Token`, whose value comes from
`ARIA_LAN_TOKEN`; with no token configured the request is refused, never silently allowed
(ADR 0042).

The middleware is plain ASGI: `BaseHTTPMiddleware` passes WebSockets straight through and
would not cover the `/listen` handshake.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os

log = logging.getLogger("uvicorn.error")

TOKEN_ENV = "ARIA_LAN_TOKEN"
TOKEN_HEADER = b"x-aria-token"

IN_PROCESS_HOST = "testclient"


def is_loopback(host: str | None) -> bool:
    """Whether the origin address is loopback. An empty origin is treated as untrusted."""
    if not host:
        return False
    raw = host.strip().lower()
    if raw in (IN_PROCESS_HOST, "localhost"):
        return True
    if raw.startswith("::ffff:"):
        raw = raw[len("::ffff:"):]
    try:
        return ipaddress.ip_address(raw).is_loopback
    except ValueError:
        return False


def token() -> str:
    return os.environ.get(TOKEN_ENV, "").strip()


def _header(scope: dict, name: bytes) -> str:
    for key, value in scope.get("headers") or ():
        if key.lower() == name:
            return value.decode("latin-1").strip()
    return ""


class LanAuthMiddleware:
    """Non-loopback origins must send `X-Aria-Token`: 503 unconfigured, 401 absent or wrong."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        host = client[0] if client else None
        if is_loopback(host):
            await self.app(scope, receive, send)
            return

        expected = token()
        kind = scope["type"]
        target = f"{scope.get('method', 'WS')} {scope.get('path', '/')}"
        if not expected:
            log.warning(
                "lan: 拒绝 %s from %s —— %s 未设置，非回环来源一律 503",
                target, host, TOKEN_ENV,
            )
            await self._reject(scope, send, 503, 1013,
                               f"{TOKEN_ENV} 未设置，Aria 未开放局域网访问")
            return

        provided = _header(scope, TOKEN_HEADER)
        if not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
            log.warning(
                "lan: 拒绝 %s from %s —— X-Aria-Token %s",
                target, host, "缺失" if not provided else "不匹配",
            )
            await self._reject(scope, send, 401, 1008, "X-Aria-Token 缺失或不匹配")
            return

        await self.app(scope, receive, send)

    async def _reject(self, scope, send, status: int, close_code: int, detail: str) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": close_code})
            return
        body = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
        headers = [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        if status == 401:
            headers.append((b"www-authenticate", b'Aria-Token realm="aria"'))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
