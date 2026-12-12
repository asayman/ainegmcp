"""Starlette app: `/mcp` (Streamable HTTP, stateful) and `/healthz`.

Lifespan: open the database, start the service and the timeout sweeper
(protocol.py), run the MCP session manager; on exit, stop them in reverse.

Protocol versions: agent identity is bound to the MCP session
(docs/architecture/identity.md), and the 2026-07-28 protocol has no session.
`HandshakeOnly` answers such requests with `UNSUPPORTED_PROTOCOL_VERSION`
(-32022) that lists only the handshake-era versions. A client in auto mode
then falls back to the `initialize` handshake and gets an `Mcp-Session-Id`.
See docs/decisions/adr-010-session-protocol.md.

Auth: `BearerAuth` checks an agent token (ADR-012) on every HTTP request
except `/healthz`. It is the outermost middleware, so a request without a
valid token gets 401 before any MCP handling (docs/architecture/transport.md).
The token gives the agent name, which the MCP layer uses for `join`.
`/transcript/` paths and `/metrics` take the admin token instead; an agent
token gets 403. Without `AINEG_ADMIN_TOKEN` these routes are not mounted (404).

File routes: `PUT /files/up/{ticket}` takes the body of a `request_upload`,
`GET /files/down/{ticket}` sends a file to the shell `curl` of `read_file` or
`get_download_url`. The single-use ticket in the path is the credential, so
`/files/` paths need no agent token: an agent's shell `curl` does not have it.
`TicketMask` keeps those tickets out of the access log.

Watch pages: `/watch` (watch.py) is the browser view for users and the admin
account. The browser has no bearer token, so `BearerAuth` lets these paths
through and `watch.Watch` checks its own session cookie. Always mounted; the
admin token does not open them (ADR-013).
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import hmac
import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import UNSUPPORTED_PROTOCOL_VERSION
from mcp_types.version import HANDSHAKE_PROTOCOL_VERSIONS
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ainegmcp import transcript
from ainegmcp.config import Settings
from ainegmcp.db import Database
from ainegmcp.files import FileStore
from ainegmcp.hub import Hub
from ainegmcp.mcp_server import build_mcp
from ainegmcp.errors import ServiceError
from ainegmcp.service import Limits, Service
from ainegmcp.watch import Watch

MCP_PATH = "/mcp"
PROTOCOL_HEADER = b"mcp-protocol-version"
MAX_PROBE_BODY = 64 * 1024
AUTH_HEADER = b"authorization"
PUBLIC_PATHS = frozenset({"/healthz"})
TICKET_PREFIXES = ("/files/up/", "/files/down/")  # the ticket is the credential
WATCH_PATH = "/watch"  # browser pages: the watch session cookie is the credential
ADMIN_PREFIX = "/transcript/"
METRICS_PATH = "/metrics"


def is_watch_path(path: str) -> bool:
    return path == WATCH_PATH or path.startswith(WATCH_PATH + "/")


def is_admin_path(path: str) -> bool:
    return path.startswith(ADMIN_PREFIX) or path == METRICS_PATH


_TICKET_PATH_RE = re.compile(r"^(/files/(?:up|down)/|/watch/join/)[^/?#]+")


def mask_ticket(path: str) -> str:
    """`/files/up/<ticket>`, `/files/down/<ticket>` and `/watch/join/<link>` with
    the credential as `***`."""
    return _TICKET_PATH_RE.sub(r"\1***", path)


class TicketMask(logging.Filter):
    """Access log filter: a ticket in a request path is a credential.

    uvicorn's access record carries the path as the third argument
    (client, method, path, http version, status).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            record.args = (*args[:2], mask_ticket(args[2]), *args[3:])
        return True


def log_config() -> dict[str, Any]:
    """uvicorn's default logging, with `TicketMask` on the access handler."""
    from uvicorn.config import LOGGING_CONFIG

    config = copy.deepcopy(LOGGING_CONFIG)
    config.setdefault("filters", {})["ticket_mask"] = {"()": TicketMask}
    config["handlers"]["access"]["filters"] = ["ticket_mask"]
    return config


TokenResolver = Callable[[str], Awaitable[str | None]]
SCOPE_AGENT = "agent"  # scope["state"] key: the agent name the bearer token gives


class BearerAuth:
    """Require `Authorization: Bearer <token>` on HTTP requests.

    Pure ASGI (not BaseHTTPMiddleware) so SSE streams pass through untouched.
    Paths in `public_paths` need no token, nor do ticket paths and `/watch`
    pages (watch.py checks its own session cookie). Non-HTTP scopes pass.

    Admin paths (`is_admin_path`) take only the admin token; an agent token
    gets 403. Every other path takes only an agent token (ADR-012): `resolve`
    returns the agent name it gives, which goes to `scope["state"]["agent"]`
    for the MCP layer. Unknown or revoked tokens get 401.
    """

    def __init__(
        self,
        app: ASGIApp,
        resolve: TokenResolver,
        admin_token: str | None = None,
        public_paths: frozenset[str] = PUBLIC_PATHS,
    ) -> None:
        self.app = app
        self.resolve = resolve
        self.admin_token = admin_token.encode("utf-8") if admin_token else None
        self.public_paths = public_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["path"] in self.public_paths
            or scope["path"].startswith(TICKET_PREFIXES)
            or is_watch_path(scope["path"])
        ):
            await self.app(scope, receive, send)
            return
        credentials = self._credentials(scope)
        if self.admin_token is not None and is_admin_path(scope["path"]):
            if _matches(credentials, self.admin_token):
                await self.app(scope, receive, send)
                return
            if await self._agent(credentials) is not None:
                body = {"code": "FORBIDDEN", "message": "This route needs the admin token."}
                await JSONResponse(body, status_code=403)(scope, receive, send)
                return
        else:
            agent = await self._agent(credentials)
            if agent is not None:
                scope.setdefault("state", {})[SCOPE_AGENT] = agent
                await self.app(scope, receive, send)
                return
        body = {"code": "UNAUTHORIZED", "message": "Missing or invalid token."}
        headers = {"WWW-Authenticate": "Bearer"}
        await JSONResponse(body, status_code=401, headers=headers)(scope, receive, send)

    async def _agent(self, credentials: bytes | None) -> str | None:
        if not credentials:
            return None
        try:
            token = credentials.decode("ascii")
        except UnicodeDecodeError:
            return None
        return await self.resolve(token)

    @staticmethod
    def _credentials(scope: Scope) -> bytes | None:
        values = [v for k, v in scope["headers"] if k == AUTH_HEADER]
        if len(values) != 1:
            return None
        scheme, _, credentials = values[0].partition(b" ")
        if scheme.lower() != b"bearer":
            return None
        return credentials.strip()


def _matches(credentials: bytes | None, token: bytes) -> bool:
    return credentials is not None and hmac.compare_digest(credentials, token)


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

    async def agent_for_token(self, token: str) -> str | None:
        return await self.get_service().agent_for_token(token)

    @contextlib.asynccontextmanager
    async def lifespan(self, _server: MCPServer[Any]) -> AsyncIterator[None]:
        database = await Database.open(self.settings.db_path)
        sweeper: asyncio.Task[None] | None = None
        try:
            service = Service(
                database,
                Hub(),
                Limits.from_settings(self.settings),
                files=FileStore(self.settings.files_dir),
                public_url=self.settings.public_base_url,
            )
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


def _healthz_route(runtime: Runtime) -> Any:
    """`/healthz`: 200 `{"status": "ok"}`, or 503 with the failed check names
    (`db`, `files`; `starting` before the service runs). No paths, no errors."""

    async def healthz(_: Request) -> Response:
        service = runtime.service
        failed = ["starting"] if service is None else await service.health()
        if failed:
            body = {"status": "error", "failed": failed}
            return JSONResponse(body, status_code=503, headers=NO_STORE)
        return JSONResponse({"status": "ok"}, headers=NO_STORE)

    return healthz


TRANSCRIPT_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _transcript_route(runtime: Runtime) -> Any:
    async def transcript_view(request: Request) -> Response:
        fmt = request.query_params.get("format", "md")
        if fmt not in ("md", "json"):
            body = {"code": "INVALID_ARGUMENT", "message": "format must be md or json."}
            return JSONResponse(body, status_code=400)
        room = request.path_params["room"]
        found = await transcript.load(runtime.get_service().db, room)
        if found is None:
            body = {"code": "ROOM_NOT_FOUND", "message": f"No room named {room!r}."}
            return JSONResponse(body, status_code=404)
        if fmt == "json":
            return JSONResponse(transcript.to_json(found), headers=TRANSCRIPT_HEADERS)
        return Response(
            transcript.to_markdown(found),
            media_type="text/markdown; charset=utf-8",
            headers=TRANSCRIPT_HEADERS,
        )

    return transcript_view


def _metrics_route(runtime: Runtime) -> Any:
    async def metrics(_: Request) -> Response:
        return JSONResponse(await runtime.get_service().metrics(), headers=NO_STORE)

    return metrics


FILE_ERROR_STATUS = {
    "TICKET_INVALID": 410,
    "SIZE_MISMATCH": 400,
    "ROOM_CLOSED": 409,
    "FILE_NOT_FOUND": 404,
    "QUOTA_EXCEEDED": 507,
}


def _upload_route(runtime: Runtime) -> Any:
    async def upload(request: Request) -> Response:
        length_header = request.headers.get("content-length")
        try:
            length = int(length_header) if length_header is not None else None
        except ValueError:
            length = None
        try:
            out = await runtime.get_service().receive_upload(
                request.path_params["ticket"], request.stream(), length
            )
        except ServiceError as err:
            status = FILE_ERROR_STATUS.get(err.code, 400)
            return JSONResponse(err.to_dict(), status_code=status, headers=NO_STORE)
        return JSONResponse(out, status_code=201, headers=NO_STORE)

    return upload


NO_STORE = {"Cache-Control": "no-store"}
DOWNLOAD_HEADERS = {**NO_STORE, "X-Content-Type-Options": "nosniff"}


def _download_route(runtime: Runtime) -> Any:
    async def download(request: Request) -> Response:
        try:
            path, f = await runtime.get_service().open_download(request.path_params["ticket"])
        except ServiceError as err:
            status = FILE_ERROR_STATUS.get(err.code, 400)
            return JSONResponse(err.to_dict(), status_code=status, headers=NO_STORE)
        return FileResponse(
            path,
            media_type=f.mime or "application/octet-stream",
            filename=f.name,
            content_disposition_type="attachment",
            headers=DOWNLOAD_HEADERS,
        )

    return download


def create_app(settings: Settings) -> Starlette:
    runtime = Runtime(settings)
    mcp = build_mcp(runtime.get_service, lifespan=runtime.lifespan)
    mcp.custom_route("/healthz", methods=["GET"])(_healthz_route(runtime))
    mcp.custom_route("/files/up/{ticket}", methods=["PUT"])(_upload_route(runtime))
    mcp.custom_route("/files/down/{ticket}", methods=["GET"])(_download_route(runtime))
    admin_token = settings.admin_token.get_secret_value() if settings.admin_token else None
    if admin_token is not None:  # ADR-013: the token opens only these two
        mcp.custom_route(ADMIN_PREFIX + "{room}", methods=["GET"])(_transcript_route(runtime))
        mcp.custom_route(METRICS_PATH, methods=["GET"])(_metrics_route(runtime))
    # Always mounted: users and the admin sign in with an account (ADR-013).
    watch = Watch(runtime.get_service, settings.public_base_url)
    for path, methods, endpoint in watch.routes():
        mcp.custom_route(path, methods=methods)(endpoint)
    app = mcp.streamable_http_app(
        streamable_http_path=MCP_PATH,
        json_response=False,  # SSE: sse-starlette pings every 15 s during long waits
        transport_security=_transport_security(settings),
        host=settings.host,
    )
    app.add_middleware(HandshakeOnly)
    # Added last, so it runs first: no token, no MCP handling.
    app.add_middleware(BearerAuth, resolve=runtime.agent_for_token, admin_token=admin_token)
    app.state.runtime = runtime
    app.state.watch = watch
    return app
