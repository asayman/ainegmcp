"""Admin watch page, stage 1 (Phase 4, task 4; K4-2).

Read-only HTML pages for the admin: the room list, one room's transcript
with its closing summary and files, and file download. Server-side HTML from
`watch_html`, no framework, no JavaScript.

Login: the admin token goes in a POST form body, never in a URL, so it
reaches neither the access log nor the browser history. A good token starts a
session: a random id in an `HttpOnly; Secure; SameSite=Strict` cookie scoped
to `/watch`. The server keeps only the SHA-256 of the id, in memory (one
process, ADR-003), so a restart or logout ends the session. Failed logins are
limited to `LOGIN_FAILURES_PER_MIN` per minute for the whole server.

`app.BearerAuth` lets `/watch` paths through without a bearer token: the
browser has none. Every route here checks the session itself, except the
stylesheet. Without `AINEG_ADMIN_TOKEN` the routes are not mounted (404).

Every response carries a strict CSP (`CSP`): scripts and styles only from
this server's static files, no inline code, no framing. Downloads are
`attachment` with `nosniff`.

Live (task 5): an open room's page follows `GET /watch/rooms/<room>/events`,
a server-sent event stream. The stream waits on the room's `Hub` version, so
it wakes on every committed change, then sends one `message` event per new
message (rendered `<li>`, `id` = seq) and one `room` event (status, turn
count, side panel). `Last-Event-ID` or `?after=<seq>` resumes. A comment line
every `PING_S` seconds finds dead connections; a stream ends after
`STREAM_MAX_S` (the browser reconnects and the session is checked again),
when the room closes, or when the session ends. At most `MAX_STREAMS` streams
are open at once. When the client goes away the response task is cancelled,
which ends the hub wait and the generator (no leak; tests check both).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)

from ainegmcp import db, transcript
from ainegmcp import watch_html as html
from ainegmcp.service import RateLimiter, Service

COOKIE = "aineg_watch"
COOKIE_PATH = "/watch"
SESSION_TTL_S = 12 * 3600
MAX_SESSIONS = 64
MAX_LOGIN_BODY = 4096
LOGIN_FAILURES_PER_MIN = 10
STATIC_DIR = Path(__file__).parent / "static"
STATIC_TYPES = {"watch.css": "text/css", "watch.js": "text/javascript"}
PING_S = 15.0
STREAM_MAX_S = 300.0
MAX_STREAMS = 32

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)
HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

LOGIN_ERROR = "Token yanlış."
LOGIN_LIMITED = "Çok fazla hatalı deneme. Bir dakika sonra tekrar dene."


class Sessions:
    """Watch sessions in memory: SHA-256 of the cookie value -> expiry."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        self._clock = clock
        self._expiry: dict[str, float] = {}

    @staticmethod
    def _key(sid: str) -> str:
        return hashlib.sha256(sid.encode("utf-8")).hexdigest()

    def create(self) -> str:
        self._prune()
        while len(self._expiry) >= MAX_SESSIONS:  # drop the oldest
            del self._expiry[min(self._expiry, key=self._expiry.__getitem__)]
        sid = secrets.token_urlsafe(32)
        self._expiry[self._key(sid)] = self._clock() + SESSION_TTL_S
        return sid

    def valid(self, sid: str | None) -> bool:
        if not sid:
            return False
        expiry = self._expiry.get(self._key(sid))
        return expiry is not None and expiry > self._clock()

    def end(self, sid: str | None) -> None:
        if sid:
            self._expiry.pop(self._key(sid), None)

    def _prune(self) -> None:
        now = self._clock()
        for key in [k for k, v in self._expiry.items() if v <= now]:
            del self._expiry[key]


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(body, status_code=status, headers=HEADERS)


def _redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303, headers=HEADERS)


def _set_cookie(response: Response, sid: str) -> None:
    response.set_cookie(
        COOKIE, sid, max_age=SESSION_TTL_S, path=COOKIE_PATH,
        secure=True, httponly=True, samesite="strict",
    )


def _clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path=COOKIE_PATH, secure=True, httponly=True, samesite="strict")


def _cross_site(request: Request) -> bool:
    """A form posted from another site (browsers send Sec-Fetch-Site)."""
    return request.headers.get("sec-fetch-site", "same-origin") not in (
        "same-origin", "none",
    )


def _plus_days(stamp: str | None, days: int) -> str | None:
    if stamp is None or days <= 0:
        return None
    t = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    return db.stamp(t + timedelta(days=days))


def _file_url(room: str, file_id: str) -> str:
    return f"{html.room_path(room)}/files/{file_id}"


def _event(name: str, data: dict[str, Any], event_id: int | None = None) -> str:
    """One SSE event. JSON keeps the data on one line."""
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _resume_seq(request: Request) -> int:
    """Last seq the client has: `Last-Event-ID` (reconnect) or `?after=`."""
    raw = request.headers.get("last-event-id") or request.query_params.get("after") or "0"
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


class Watch:
    """The watch routes. `service` returns the running service."""

    def __init__(self, admin_token: str, service: Any) -> None:
        self._token = admin_token.encode("utf-8")
        self._service = service
        self.sessions = Sessions()
        self._failures = RateLimiter(LOGIN_FAILURES_PER_MIN)
        self.streams = 0  # open event streams

    def routes(self) -> list[tuple[str, list[str], Any]]:
        return [
            (html.ROOMS_PATH, ["GET"], self.rooms),
            (html.LOGIN_PATH, ["GET", "POST"], self.login),
            (html.LOGOUT_PATH, ["POST"], self.logout),
            ("/watch/static/{name}", ["GET"], self.static),
            ("/watch/rooms/{room}", ["GET"], self.room),
            ("/watch/rooms/{room}/events", ["GET"], self.events),
            ("/watch/rooms/{room}/files/{file_id}", ["GET"], self.download),
        ]

    def _signed_in(self, request: Request) -> bool:
        return self.sessions.valid(request.cookies.get(COOKIE))

    # --- Session routes ------------------------------------------------------

    async def login(self, request: Request) -> Response:
        if request.method == "GET":
            if self._signed_in(request):
                return _redirect(html.ROOMS_PATH)
            return _page(html.login_page())
        if _cross_site(request):
            return _page(html.login_page(LOGIN_ERROR), 403)
        if self._failures.retry_after("login") is not None:
            return _page(html.login_page(LOGIN_LIMITED), 429)
        token = await self._form_token(request)
        if token is None or not hmac.compare_digest(token.encode("utf-8"), self._token):
            self._failures.record("login")
            return _page(html.login_page(LOGIN_ERROR), 401)
        response = _redirect(html.ROOMS_PATH)
        _set_cookie(response, self.sessions.create())
        return response

    @staticmethod
    async def _form_token(request: Request) -> str | None:
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_LOGIN_BODY:
                return None
        try:
            values = parse_qs(body.decode("utf-8"), max_num_fields=4).get("token", [])
        except (UnicodeDecodeError, ValueError):
            return None
        return values[0].strip() if len(values) == 1 else None

    async def logout(self, request: Request) -> Response:
        self.sessions.end(request.cookies.get(COOKIE))
        response = _redirect(html.LOGIN_PATH)
        _clear_cookie(response)
        return response

    async def static(self, request: Request) -> Response:
        name = request.path_params["name"]
        media = STATIC_TYPES.get(name)  # a fixed list: no path from the URL
        if media is None:
            return Response("Not found.", status_code=404, headers=HEADERS)
        return FileResponse(
            STATIC_DIR / name,
            media_type=f"{media}; charset=utf-8",
            headers={**HEADERS, "Cache-Control": "no-cache"},
        )

    # --- Read routes ---------------------------------------------------------

    async def rooms(self, request: Request) -> Response:
        if not self._signed_in(request):
            return _redirect(html.LOGIN_PATH)
        status = request.query_params.get("status")
        if status not in ("open", "closed"):
            status = None
        service: Service = self._service()
        async with service.db.read() as c:
            rooms = await db.list_rooms(c)
            rows = [await self._row(c, service, r) for r in rooms]
        counts = html.RoomCounts(
            open=sum(r.status == "open" for r in rows),
            closed=sum(r.status == "closed" for r in rows),
        )
        shown = [r for r in rows if status is None or r.status == status]
        shown.sort(key=lambda r: r.last_message_at or r.created_at, reverse=True)
        return _page(html.rooms_page(shown, counts, status))

    @staticmethod
    async def _row(c: Any, service: Service, r: db.Room) -> html.RoomRow:
        members = [m.agent for m in await db.list_members(c, r.name)]
        turns = r.turns_at_purge if r.turns_at_purge is not None else await db.count_turns(c, r.name)
        last = await db.last_message_at(c, r.name)
        return Watch._room_row(service, r, members, turns, last)

    @staticmethod
    def _room_row(
        service: Service, r: db.Room, members: list[str], turns: int, last: str | None
    ) -> html.RoomRow:
        purge_at = None
        if r.status == "closed" and r.purged_at is None:
            purge_at = _plus_days(r.closed_at, service.limits.closed_room_ttl_days)
        return html.RoomRow(
            name=r.name, topic=r.topic, status=r.status, closed_reason=r.closed_reason,
            members=members, turns=turns, max_turns=r.max_turns, last_message_at=last,
            created_at=r.created_at, created_by=r.created_by,
            purge_at=purge_at, purged_at=r.purged_at,
        )

    async def room(self, request: Request) -> Response:
        if not self._signed_in(request):
            return _redirect(html.LOGIN_PATH)
        name = request.path_params["room"]
        page = await self._load(self._service(), name)
        if page is None:
            return _page(html.not_found_page(name), 404)
        return _page(html.room_page(page))

    async def _load(self, service: Service, name: str) -> html.RoomPage | None:
        found = await transcript.load(service.db, name)
        if found is None:
            return None
        async with service.db.read() as c:
            ready = await db.list_files(c, name)
        r = found.room
        last = found.messages[-1].created_at if found.messages else None
        ttl = service.limits.file_ttl_days

        def ref(file_id: str) -> html.FileRef:
            f = found.files.get(file_id)
            if f is None:
                return html.FileRef(file_id, 0, None, True, None)
            ok = f.status == "ready"
            return html.FileRef(
                f.name, f.version, f.size, not ok, _file_url(name, f.id) if ok else None
            )

        return html.RoomPage(
            room=self._room_row(service, r, found.members, found.turns, last),
            summary=r.summary,
            turn_holder=r.turn_holder if r.status == "open" else None,
            accepted_by=r.accepted,
            messages=[
                html.MessageView(
                    seq=m.seq, kind=m.kind, sender=m.sender, to=m.to_agent, text=m.text,
                    intent=m.intent, summary=m.summary, reply_to=m.reply_to,
                    created_at=m.created_at,
                    file=ref(m.file_id) if m.file_id is not None else None,
                    attachments=[ref(i) for i in m.attachments or ()],
                )
                for m in found.messages
            ],
            files=[
                html.FileRow(
                    name=f.name, version=f.version, size=f.size, mime=f.mime,
                    uploader=f.uploader, note=f.note, created_at=f.created_at,
                    expires_at=_plus_days(f.created_at, ttl),
                    download_url=_file_url(name, f.id),
                )
                for f in sorted(ready, key=lambda f: f.created_at, reverse=True)
            ],
        )

    # --- Live events (task 5) ------------------------------------------------

    async def events(self, request: Request) -> Response:
        # EventSource cannot follow a login redirect: plain status codes here.
        if not self._signed_in(request):
            return Response("Oturum yok.", status_code=401, headers=HEADERS)
        name = request.path_params["room"]
        service: Service = self._service()
        if await self._load(service, name) is None:
            return Response("Oda bulunamadı.", status_code=404, headers=HEADERS)
        if self.streams >= MAX_STREAMS:
            return Response("Çok fazla canlı bağlantı.", status_code=503, headers=HEADERS)
        stream = self._stream(service, name, _resume_seq(request), request.cookies.get(COOKIE))
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={**HEADERS, "X-Accel-Buffering": "no"},
        )

    async def _stream(
        self, service: Service, name: str, after: int, sid: str | None
    ) -> AsyncIterator[str]:
        self.streams += 1
        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + STREAM_MAX_S
            yield "retry: 3000\n\n"
            while True:
                since = service.hub.version(name)  # before reading: no lost wakeup
                page = await self._load(service, name)
                if page is None or not self.sessions.valid(sid):
                    return
                for m in page.messages:
                    if m.seq > after:
                        item = html.message_item(m, page.room.members)
                        yield _event("message", {"seq": m.seq, "html": item}, m.seq)
                        after = m.seq
                yield _event("room", {
                    "status": page.room.status,
                    "state": html.room_state(page.room),
                    "aside": html.aside(page),
                })
                if page.room.status != "open":
                    return  # the page reloads to show the closing
                while True:
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        return
                    if await service.hub.wait(name, since, min(PING_S, remaining)):
                        break
                    if not self.sessions.valid(sid):
                        return
                    yield ": ping\n\n"
        finally:
            self.streams -= 1

    async def download(self, request: Request) -> Response:
        if not self._signed_in(request):
            return _redirect(html.LOGIN_PATH)
        room = request.path_params["room"]
        file_id = request.path_params["file_id"]
        service: Service = self._service()
        async with service.db.read() as c:
            f = await db.get_file(c, file_id)
        path: Path | None = None
        if f is not None and f.room == room and f.status == "ready" and service.files is not None:
            try:
                path = service.files.path(room, file_id)
            except ValueError:
                path = None
        if f is None or path is None or not path.is_file():
            return Response(
                "Dosya bulunamadı.", status_code=404,
                media_type="text/plain; charset=utf-8", headers=HEADERS,
            )
        return FileResponse(
            path,
            media_type=f.mime or "application/octet-stream",
            filename=f.name,
            content_disposition_type="attachment",
            headers=HEADERS,
        )
