"""Starlette app: `/mcp` (Streamable HTTP, stateful) and `/healthz`.

Lifespan: open the database, start the service and the timeout sweeper
(protocol.py), run the MCP session manager; on exit, stop them in reverse.

Protocol versions: agent identity is bound to the MCP session
(docs/architecture/identity.md), and the 2026-07-28 protocol has no session.
`HandshakeOnly` answers such requests with `UNSUPPORTED_PROTOCOL_VERSION`
(-32022) that lists only the handshake-era versions. A client in auto mode
then falls back to the `initialize` handshake and gets an `Mcp-Session-Id`.
See docs/decisions/adr-010-session-protocol.md.

Auth (task 8), `/transcript` (task 9) and file routes (Phase 3) come later.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import UNSUPPORTED_PROTOCOL_VERSION
from mcp_types.version import HANDSHAKE_PROTOCOL_VERSIONS
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ainegmcp.config import Settings
from ainegmcp.db import Database
from ainegmcp.hub import Hub
from ainegmcp.mcp_server import build_mcp
from ainegmcp.service import Limits, Service

MCP_PATH = "/mcp"
PROTOCOL_HEADER = b"mcp-protocol-version"
MAX_PROBE_BODY = 64 * 1024


class HandshakeOnly:
    """Reject sessionless (2026-07-28 and later) MCP requests with -32022."""

    def __init__(self, app: ASGIApp, path: str = MCP_PATH) -> None:
        self.app = app
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].rstrip("/") != self.path:
            await self.app(scope, receive, send)
            return
        version = next(
            (v.decode("latin-1") for k, v in scope["headers"] if k == PROTOCOL_HEADER), None
        )
        if version is None or version in HANDSHAKE_PROTOCOL_VERSIONS:
            await self.app(scope, receive, send)
            return
        request_id = await self._request_id(receive) if scope["method"] == "POST" else None
        body = {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {
                "code": UNSUPPORTED_PROTOCOL_VERSION,
                "message": "This server needs a session: use the initialize handshake.",
                "data": {"supported": list(HANDSHAKE_PROTOCOL_VERSIONS), "requested": version},
            },
        }
        await JSONResponse(body, status_code=400)(scope, receive, send)

    @staticmethod
    async def _request_id(receive: Receive) -> Any:
        chunks: list[bytes] = []
        size = 0
        while True:
            message: Message = await receive()
            if message["type"] != "http.request":
                return None
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > MAX_PROBE_BODY:
                return None
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        try:
            decoded = json.loads(b"".join(chunks))
        except ValueError:
            return None
        return decoded.get("id") if isinstance(decoded, dict) else None


def _transport_security(settings: Settings) -> TransportSecuritySettings:
    """DNS rebinding protection for localhost plus the public host behind the proxy."""
    public = urlsplit(settings.public_base_url)
    host = public.hostname or "localhost"
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", host, f"{host}:*"]
    origins = [
        "http://127.0.0.1:*",
        "http://localhost:*",
        "http://[::1]:*",
        f"{public.scheme}://{public.netloc}",
    ]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins
    )


class Runtime:
    """Holds the running service for the tools. Set in lifespan."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.service: Service | None = None

    def get_service(self) -> Service:
        if self.service is None:
            raise RuntimeError("service is not running")
        return self.service

    @contextlib.asynccontextmanager
    async def lifespan(self, _server: MCPServer[Any]) -> AsyncIterator[None]:
        database = await Database.open(self.settings.db_path)
        sweeper: asyncio.Task[None] | None = None
        try:
            service = Service(database, Hub(), Limits.from_settings(self.settings))
            await service.start()
            self.service = service
            sweeper = asyncio.create_task(service.run_sweeper(), name="ainegmcp-sweeper")
            yield
        finally:
            if sweeper is not None:
                sweeper.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sweeper
            self.service = None
            await database.close()


async def healthz(_: Request) -> Response:
    return JSONResponse({"status": "ok"})


def create_app(settings: Settings) -> Starlette:
    runtime = Runtime(settings)
    mcp = build_mcp(runtime.get_service, lifespan=runtime.lifespan)
    mcp.custom_route("/healthz", methods=["GET"])(healthz)
    app = mcp.streamable_http_app(
        streamable_http_path=MCP_PATH,
        json_response=False,  # SSE: sse-starlette pings every 15 s during long waits
        transport_security=_transport_security(settings),
        host=settings.host,
    )
    app.add_middleware(HandshakeOnly)
    app.state.runtime = runtime
    return app
