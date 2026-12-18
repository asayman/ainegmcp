"""Watch pages (Phase 4, task 4; K4-2; ADR-012; ADR-013).

HTML pages for users and the admin: the room list, one room's transcript
with its closing summary and files, file download, and the account pages.
Server-side HTML from `watch_html`, no framework. The only script is the
static `watch.js` (live updates, local times); every page works without it.

Login: username and password go in a POST form body, never in a URL, so
they reach neither the access log nor the browser history. The admin is a
user row with `is_admin = 1` (ADR-013) and signs in with the same form; the
admin token does not open `/watch`. A good login starts a session: a random
id in an `HttpOnly; Secure; SameSite=Strict` cookie scoped to `/watch`. The
session holds the user id; whether the user is the admin is read from the
database on each request. The server keeps only the SHA-256 of the id, in
memory (one process, ADR-003), so a restart or logout ends the session.
Failed logins are limited to `LOGIN_FAILURES_PER_MIN` per minute per
username and per client IP.

`app.BearerAuth` lets `/watch` paths through without a bearer token: the
browser has none. Every route here checks the session itself, except the
stylesheet. The routes are always mounted.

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
import json
import secrets
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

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
from ainegmcp.errors import ServiceError
from ainegmcp.service import RESERVED_USERNAMES, RateLimiter, Service

COOKIE = "aineg_watch"
COOKIE_PATH = "/watch"
SESSION_TTL_S = 12 * 3600
MAX_SESSIONS = 256
MAX_LOGIN_BODY = 4096
MAX_FORM_FIELDS = 8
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
    # same-origin, not no-referrer: with no-referrer browsers send `Origin: null`
    # on the page's own form POSTs and the Origin check refuses them.
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}

LOGIN_ERROR = "Kullanıcı adı ya da şifre yanlış."
LOGIN_LIMITED = "Çok fazla hatalı deneme. Bir dakika sonra tekrar dene."
FOREIGN_ORIGIN = "Bu form başka bir siteden gönderildi; işlem yapılmadı."
PASSWORDS_DIFFER = "İki şifre aynı değil."
JOIN_ERRORS = {
    "INVALID_NAME": "Kullanıcı adı kurala uymuyor.",
    "PASSWORD_TOO_SHORT": "Şifre en az 12 karakter olmalı.",
    "INVALID_ARGUMENT": "Şifre çok uzun.",
    "USERNAME_TAKEN": "Bu kullanıcı adı alınmış. Başka bir ad seç.",
}
USERNAME_RESERVED = "Bu kullanıcı adı ayrılmış. Başka bir ad seç."
AGENT_ERRORS = {
    "INVALID_NAME": "Ad kurala uymuyor: küçük harfle başlar, 2-32 karakter, sadece a-z, 0-9, _ ve -.",
    "NAME_TAKEN": "Bu ad alınmış. Başka bir ad seç.",
    "AGENT_LIMIT": f"En çok {html.MAX_AGENTS} agent ekleyebilirsin.",
    "AGENT_NOT_FOUND": "Bu adda agent'ın yok.",
}
ADMIN_USER_ERROR = "Admin hesabı CLI ile yönetilir."

Principal = int  # a session always belongs to a user id (ADR-013)


class Sessions:
    """Watch sessions in memory: SHA-256 of the cookie value -> expiry and user id."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        self._clock = clock
        self._expiry: dict[str, float] = {}
        self._principal: dict[str, Principal] = {}

    @staticmethod
    def _key(sid: str) -> str:
        return hashlib.sha256(sid.encode("utf-8")).hexdigest()

    def create(self, principal: Principal) -> str:
        self._prune()
        while len(self._expiry) >= MAX_SESSIONS:  # drop the oldest
            self._drop(min(self._expiry, key=self._expiry.__getitem__))
        sid = secrets.token_urlsafe(32)
        key = self._key(sid)
        self._expiry[key] = self._clock() + SESSION_TTL_S
        self._principal[key] = principal
        return sid

    def principal(self, sid: str | None) -> Principal | None:
        """The user id, or None when the session is unknown or expired."""
        if not sid:
            return None
        key = self._key(sid)
        expiry = self._expiry.get(key)
        if expiry is None or expiry <= self._clock():
            return None
        return self._principal.get(key)

    def valid(self, sid: str | None) -> bool:
        return self.principal(sid) is not None

    def end(self, sid: str | None) -> None:
        if sid:
            self._drop(self._key(sid))

    def end_user(self, user_id: int) -> None:
        """End every session of the user (disabled account, new password)."""
        for key in [k for k, p in self._principal.items() if p == user_id]:
            self._drop(key)

    def _drop(self, key: str) -> None:
        self._expiry.pop(key, None)
        self._principal.pop(key, None)

    def _prune(self) -> None:
        now = self._clock()
        for key in [k for k, v in self._expiry.items() if v <= now]:
            self._drop(key)


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(body, status_code=status, headers=HEADERS)


def _redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303, headers=HEADERS)


def _set_cookie(response: Response, sid: str) -> None:
    # `Secure` is always set: the server runs behind HTTPS. For local work use
    # http://localhost, which browsers treat as a secure origin; on another
    # plain HTTP host the browser drops the cookie and login does not stick.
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


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "-"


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

    def __init__(self, service: Any, public_url: str) -> None:
        self._service = service
        self._origin = _origin(public_url)
        self.sessions = Sessions()
        self._failures = RateLimiter(LOGIN_FAILURES_PER_MIN)
        self.streams = 0  # open event streams

    def routes(self) -> list[tuple[str, list[str], Any]]:
        return [
            (html.ROOMS_PATH, ["GET"], self.rooms),
            (html.LOGIN_PATH, ["GET", "POST"], self.login),
            (html.LOGOUT_PATH, ["POST"], self.logout),
            (html.JOIN_PREFIX + "{token}", ["GET", "POST"], self.join),
            (html.ADMIN_PATH, ["GET"], self.admin),
            (html.INVITES_PATH, ["POST"], self.invite),
            ("/watch/admin/users/{user_id:int}/{action}", ["POST"], self.user_action),
            (html.ADMIN_AGENTS_PATH, ["POST"], self.assign),
            (html.AGENTS_PATH, ["GET", "POST"], self.agents),
            (html.AGENTS_PATH + "/{name}/{action}", ["POST"], self.agent_action),
            ("/watch/static/{name}", ["GET"], self.static),
            ("/watch/rooms/{room}", ["GET"], self.room),
            ("/watch/rooms/{room}/events", ["GET"], self.events),
            ("/watch/rooms/{room}/files/{file_id}", ["GET"], self.download),
        ]

    def _principal(self, request: Request) -> Principal | None:
        return self.sessions.principal(request.cookies.get(COOKIE))

    async def _viewer(self, request: Request) -> db.User | None:
        """The signed-in open user (the admin too), or None (no session).

        The row is read on every request, so `is_admin` and `disabled_at` are
        current. A disabled user's session ends here.
        """
        principal = self._principal(request)
        if principal is None:
            return None
        user = await self._service().get_user(principal)
        if user is None or user.disabled_at is not None:
            self.sessions.end(request.cookies.get(COOKIE))
            return None
        return user

    async def _hidden(self, viewer: db.User, room: str) -> bool:
        """True if a user may not see the room: none of their agents is a member.

        Access is decided in the service (ADR-012); the admin sees every room.
        """
        if viewer.is_admin:
            return False
        return not await self._service().room_visible(viewer.id, room)

    def _foreign(self, request: Request) -> bool:
        """A POST that did not come from this server's own pages (ADR-012).

        The `Origin` header must be the public URL's origin; browsers send it
        on every form POST. `Sec-Fetch-Site` is checked too.
        """
        origin = request.headers.get("origin")
        return _cross_site(request) or origin is None or origin.lower() != self._origin

    def _start(self, principal: Principal, path: str = html.ROOMS_PATH) -> Response:
        response = _redirect(path)
        _set_cookie(response, self.sessions.create(principal))
        return response

    # --- Session routes ------------------------------------------------------

    async def login(self, request: Request) -> Response:
        if request.method == "GET":
            if self._principal(request) is not None:
                return _redirect(html.ROOMS_PATH)
            return _page(html.login_page())
        if self._foreign(request):
            return _page(html.login_page(FOREIGN_ORIGIN), 403)
        form = await self._form(request)
        if form is None:
            return _page(html.login_page(LOGIN_ERROR), 400)
        # A `token` field (the old admin login, ADR-013) is ignored: no username
        # and password, so it fails like any wrong login.
        username = form.get("username", "")
        keys = (f"ip:{_client_ip(request)}", f"user:{username}")
        if any(self._failures.retry_after(k) is not None for k in keys):
            return _page(html.login_page(LOGIN_LIMITED, username=username), 429)
        user = await self._service().authenticate(username, form.get("password", ""))
        if user is None:
            for k in keys:
                self._failures.record(k)
            return _page(html.login_page(LOGIN_ERROR, username=username), 401)
        return self._start(user.id)

    @staticmethod
    async def _form(request: Request) -> dict[str, str] | None:
        """The urlencoded form body: one value per field. None if too big or malformed."""
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_LOGIN_BODY:
                return None
        try:
            fields = parse_qs(
                body.decode("utf-8"), keep_blank_values=True, max_num_fields=MAX_FORM_FIELDS
            )
        except (UnicodeDecodeError, ValueError):
            return None
        if any(len(v) != 1 for v in fields.values()):
            return None
        return {k: v[0] for k, v in fields.items()}

    async def logout(self, request: Request) -> Response:
        if self._foreign(request):
            return Response("Yabancı kaynak.", status_code=403, headers=HEADERS)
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

    # --- Accounts (ADR-012) ---------------------------------------------------

    async def join(self, request: Request) -> Response:
        """Invite (`register`) or reset link: `/watch/join/<token>`.

        The token is a credential in the path, like a file ticket: app.py
        masks it in the access log, and `Referrer-Policy: same-origin` keeps
        it out of other sites' logs.
        """
        token = request.path_params["token"]
        service: Service = self._service()
        found = await service.open_link(token)
        if found is None:
            return _page(html.link_invalid_page(), 410)
        invite, user = found
        username = user.username if user is not None else ""
        if request.method == "GET":
            return _page(html.join_page(invite.purpose, username=username))
        if self._foreign(request):
            return _page(html.join_page(invite.purpose, username=username, error=FOREIGN_ORIGIN), 403)
        form = await self._form(request) or {}
        password = form.get("password", "")
        if invite.purpose == "register":
            username = form.get("username", "").strip()
        if password != form.get("password_confirm", ""):
            return _page(html.join_page(invite.purpose, username=username, error=PASSWORDS_DIFFER), 400)
        try:
            if invite.purpose == "register":
                user = await service.register(token, username, password)
            else:
                user = await service.reset_password(token, password)
                self.sessions.end_user(user.id)
        except ServiceError as err:
            if err.code == "LINK_INVALID":
                return _page(html.link_invalid_page(), 410)
            message = JOIN_ERRORS.get(err.code, err.message)
            if err.code == "INVALID_NAME" and username in RESERVED_USERNAMES:
                message = USERNAME_RESERVED
            return _page(html.join_page(invite.purpose, username=username, error=message), 400)
        return self._start(user.id)

    async def admin(self, request: Request) -> Response:
        viewer = await self._viewer(request)
        if viewer is None:
            return _redirect(html.LOGIN_PATH)
        if not viewer.is_admin:
            return _page(html.missing_page(user=True), 404)
        return await self._admin_page()

    async def _admin_page(
        self, new_link: html.NewLink | None = None, notice: str | None = None, status: int = 200
    ) -> Response:
        rows = [
            html.UserRow(
                id=u.id, username=u.username, created_at=u.created_at,
                disabled_at=u.disabled_at, agent_count=n, is_admin=bool(u.is_admin),
            )
            for u, n in await self._service().user_rows()
        ]
        unowned = await self._service().unowned_agents()
        return _page(
            html.admin_page(rows, new_link=new_link, notice=notice, unowned=unowned), status
        )

    async def _admin_post(self, request: Request) -> Response | None:
        """None if this is an admin POST from our own page, else the refusal."""
        viewer = await self._viewer(request)
        if viewer is None:
            return _redirect(html.LOGIN_PATH)
        if not viewer.is_admin:
            return _page(html.missing_page(user=True), 404)
        if self._foreign(request):
            return Response(FOREIGN_ORIGIN, status_code=403, headers=HEADERS)
        return None

    def _link(self, token: str, invite: db.Invite, username: str | None) -> html.NewLink:
        return html.NewLink(
            url=f"{self._origin}{html.JOIN_PREFIX}{token}",
            purpose=invite.purpose, expires_at=invite.expires_at, username=username,
        )

    async def invite(self, request: Request) -> Response:
        refused = await self._admin_post(request)
        if refused is not None:
            return refused
        token, invite = await self._service().create_link("register")
        return await self._admin_page(new_link=self._link(token, invite, None))

    async def user_action(self, request: Request) -> Response:
        refused = await self._admin_post(request)
        if refused is not None:
            return refused
        service: Service = self._service()
        user_id: int = request.path_params["user_id"]
        action = request.path_params["action"]
        user = await service.get_user(user_id)
        if user is None or action not in ("reset", "disable"):
            return _page(html.missing_page(user=True), 404)
        if user.is_admin:  # ADR-013: the admin account changes only by CLI
            return await self._admin_page(notice=ADMIN_USER_ERROR, status=409)
        if action == "disable":
            await service.disable_user(user_id)
            self.sessions.end_user(user_id)
            return await self._admin_page(notice=f"{user.username} hesabı kapatıldı.")
        try:
            token, invite = await service.create_link("reset", user_id)
        except ServiceError:
            return await self._admin_page(notice=f"{user.username} hesabı kapalı.", status=409)
        return await self._admin_page(new_link=self._link(token, invite, user.username))

    async def assign(self, request: Request) -> Response:
        """Admin gives an unowned agent name (registered before accounts) to a user."""
        refused = await self._admin_post(request)
        if refused is not None:
            return refused
        form = await self._form(request) or {}
        name = form.get("name", "")
        try:
            agent = await self._service().assign_agent(int(form.get("user_id", "")), name)
        except (ValueError, ServiceError):
            return await self._admin_page(notice=f"{name} atanamadı.", status=409)
        user = await self._service().get_user(agent.owner_id)  # type: ignore[arg-type]
        owner = user.username if user is not None else ""
        return await self._admin_page(notice=f"{name} adı {owner} kullanıcısına atandı.")

    # --- Agent names and tokens (ADR-012) ----------------------------------------

    async def _user(self, request: Request) -> db.User | Response:
        """The signed-in open user, or the response for anyone else.

        No session: login page. Admin: 404 (the admin has no agents). A
        disabled user's session ends. A POST must come from our own pages.
        """
        user = await self._viewer(request)
        if user is None:
            return _redirect(html.LOGIN_PATH)
        if user.is_admin:
            return _page(html.missing_page(admin=True), 404)
        if request.method == "POST" and self._foreign(request):
            return Response(FOREIGN_ORIGIN, status_code=403, headers=HEADERS)
        return user

    async def _agents_page(
        self,
        user: db.User,
        *,
        new_token: html.NewToken | None = None,
        error: str | None = None,
        notice: str | None = None,
        name: str = "",
        status: int = 200,
    ) -> Response:
        rows = [
            html.AgentRow(
                name=a.name, created_at=a.created_at, last_seen=a.last_seen,
                token_created_at=t.created_at if t else None,
                token_last_used_at=t.last_used_at if t else None,
            )
            for a, t in await self._service().agent_rows(user.id)
        ]
        body = html.agents_page(
            user.username, rows, new_token=new_token, error=error, notice=notice, name=name
        )
        return _page(body, status)

    async def agents(self, request: Request) -> Response:
        """GET: the user's agent names. POST: add a name (form field `name`)."""
        user = await self._user(request)
        if isinstance(user, Response):
            return user
        if request.method == "GET":
            return await self._agents_page(user)
        form = await self._form(request) or {}
        name = form.get("name", "").strip()
        try:
            await self._service().add_agent(user.id, name)
        except ServiceError as err:
            message = AGENT_ERRORS.get(err.code, err.message)
            return await self._agents_page(user, error=message, name=name, status=400)
        return await self._agents_page(user, notice=f"{name} eklendi. Şimdi token üret.")

    async def agent_action(self, request: Request) -> Response:
        """`token`: new token, shown once in this response only. `revoke`: revoke the live token."""
        user = await self._user(request)
        if isinstance(user, Response):
            return user
        name = request.path_params["name"]
        action = request.path_params["action"]
        service: Service = self._service()
        try:
            if action == "token":
                token = await service.issue_agent_token(user.id, name)
                return await self._agents_page(user, new_token=html.NewToken(agent=name, token=token))
            if action == "revoke":
                done = await service.revoke_agent_token(user.id, name)
                notice = f"{name} token'ı iptal edildi." if done else f"{name} için geçerli token yok."
                return await self._agents_page(user, notice=notice)
        except ServiceError as err:
            message = AGENT_ERRORS.get(err.code, err.message)
            return await self._agents_page(user, error=message, status=404)
        return _page(html.missing_page(user=True), 404)

    async def rooms(self, request: Request) -> Response:
        viewer = await self._viewer(request)
        if viewer is None:
            return _redirect(html.LOGIN_PATH)
        user = not viewer.is_admin
        status = request.query_params.get("status")
        if status not in ("open", "closed"):
            status = None
        service: Service = self._service()
        if user:
            rooms = await service.visible_rooms(viewer.id)
        else:
            async with service.db.read() as c:
                rooms = await db.list_rooms(c)
        async with service.db.read() as c:
            rows = [await self._row(c, service, r) for r in rooms]
        counts = html.RoomCounts(
            open=sum(r.status == "open" for r in rows),
            closed=sum(r.status == "closed" for r in rows),
        )
        shown = [r for r in rows if status is None or r.status == status]
        shown.sort(key=lambda r: r.last_message_at or r.created_at, reverse=True)
        return _page(html.rooms_page(shown, counts, status, user=user))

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
        viewer = await self._viewer(request)
        if viewer is None:
            return _redirect(html.LOGIN_PATH)
        user = not viewer.is_admin
        name = request.path_params["room"]
        # A room the user may not see is reported like a missing one (ADR-012).
        page = None if await self._hidden(viewer, name) else await self._load(self._service(), name)
        if page is None:
            return _page(html.not_found_page(name, user=user), 404)
        return _page(html.room_page(page, user=user))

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
        viewer = await self._viewer(request)
        if viewer is None:
            return Response("Oturum yok.", status_code=401, headers=HEADERS)
        name = request.path_params["room"]
        service: Service = self._service()
        if await self._hidden(viewer, name) or await self._load(service, name) is None:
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
        viewer = await self._viewer(request)
        if viewer is None:
            return _redirect(html.LOGIN_PATH)
        room = request.path_params["room"]
        file_id = request.path_params["file_id"]
        service: Service = self._service()
        f = None
        if not await self._hidden(viewer, room):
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
