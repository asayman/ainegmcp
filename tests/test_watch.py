"""Admin watch page, stage 1 (Phase 4, task 4): login, session, read pages, download."""

import logging
from contextlib import AsyncExitStack
from typing import Any

import httpx2
import pytest
from conftest import ADMIN_PASSWORD, ADMIN_TOKEN, ADMIN_USER, agent_token
from mcp_helpers import client, ok

from ainegmcp import watch
from ainegmcp.watch import COOKIE, CSP, LOGIN_FAILURES_PER_MIN, SESSION_TTL_S, Sessions

EVIL = "<script>alert(1)</script>\"'"
ORIGIN = "http://localhost:8000"  # conftest public_url


async def _req(
    base: str, method: str, path: str, sid: str | None = None, **kw: Any
) -> httpx2.Response:
    # Secure cookies are not sent over http by a cookie jar: pass the header by hand.
    headers = dict(kw.pop("headers", {}))
    if method == "POST":
        headers.setdefault("Origin", ORIGIN)  # ADR-012: every POST names our origin
    if sid is not None:
        headers["Cookie"] = f"{COOKIE}={sid}"
    async with httpx2.AsyncClient(base_url=base, follow_redirects=False) as http:
        return await http.request(method, path, headers=headers, **kw)


async def _login(
    base: str, password: str = ADMIN_PASSWORD, username: str = ADMIN_USER, **kw: Any
) -> httpx2.Response:
    """Sign in as the admin account (ADR-013)."""
    data = {"username": username, "password": password}
    return await _req(base, "POST", "/watch/login", data=data, **kw)


async def _session(base: str) -> str:
    r = await _login(base)
    assert r.status_code == 303, r.text
    sid = r.cookies.get(COOKIE)
    assert sid
    return sid


async def test_mounted_without_admin_token_or_admin(base_url: str) -> None:
    """ADR-013: /watch is open with no AINEG_ADMIN_TOKEN and no admin account."""
    r = await _req(base_url, "GET", "/watch")
    assert r.status_code == 303 and r.headers["location"] == "/watch/login"
    assert (await _req(base_url, "GET", "/watch/login")).status_code == 200
    assert (await _req(base_url, "GET", "/watch/static/watch.css")).status_code == 200


@pytest.mark.parametrize(
    "path", ["/watch", "/watch/rooms/konu", "/watch/rooms/konu/files/01JABCDEFGHJKMNPQRSTVWXYZ0"]
)
async def test_no_session_redirects_to_login(admin_url: str, path: str) -> None:
    for headers in ({}, {"Authorization": f"Bearer {ADMIN_TOKEN}"}):
        r = await _req(admin_url, "GET", path, headers=headers)
        assert r.status_code == 303 and r.headers["location"] == "/watch/login"
    r = await _req(admin_url, "GET", path, sid="made-up")
    assert r.status_code == 303


async def test_login_page_is_a_post_form_under_csp(admin_url: str) -> None:
    r = await _req(admin_url, "GET", "/watch/login")
    assert r.status_code == 200
    assert r.headers["content-security-policy"] == CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
    # Not "no-referrer": with it, browsers send `Origin: null` on the page's
    # own form POSTs, and the Origin check refuses every login (bug 2026-12-12).
    assert r.headers["referrer-policy"] == "same-origin"
    assert 'method="post"' in r.text
    assert 'name="username"' in r.text and 'name="password"' in r.text
    assert 'name="token"' not in r.text and "AINEG_ADMIN_TOKEN" not in r.text  # ADR-013
    assert "set-cookie" not in r.headers


async def test_token_in_query_does_not_log_in(admin_url: str) -> None:
    r = await _req(admin_url, "GET", f"/watch/login?token={ADMIN_TOKEN}")
    assert r.status_code == 200 and "set-cookie" not in r.headers
    assert ADMIN_TOKEN not in r.text


@pytest.mark.parametrize("token", ["", "aineg_test_alice", "x" * 64, ADMIN_TOKEN])
async def test_token_field_login_is_refused(admin_url: str, token: str) -> None:
    """ADR-013: the old admin token form is gone; a `token` field is a failed login."""
    await agent_token(admin_url, "alice")  # a real agent token does not open /watch
    r = await _req(admin_url, "POST", "/watch/login", data={"token": token})
    assert r.status_code == 401
    assert "set-cookie" not in r.headers
    assert watch.LOGIN_ERROR in r.text
    assert token == "" or token not in r.text


@pytest.mark.parametrize("password", ["", "wrong password!!", ADMIN_TOKEN])
async def test_wrong_admin_password_is_refused(admin_url: str, password: str) -> None:
    r = await _login(admin_url, password)
    assert r.status_code == 401 and "set-cookie" not in r.headers
    assert password == "" or password not in r.text


async def test_login_sets_strict_cookie(admin_url: str) -> None:
    r = await _login(admin_url)
    assert r.status_code == 303 and r.headers["location"] == "/watch"
    cookie = r.headers["set-cookie"]
    parts = {p.strip().split("=")[0].lower() for p in cookie.split(";")}
    assert {"httponly", "secure", "samesite", "path", "max-age"} <= parts
    assert "samesite=strict" in cookie.lower() and "path=/watch" in cookie.lower()
    assert ADMIN_PASSWORD not in cookie
    sid = r.cookies[COOKIE]
    assert (await _req(admin_url, "GET", "/watch", sid=sid)).status_code == 200
    r = await _req(admin_url, "GET", "/watch/login", sid=sid)
    assert r.status_code == 303 and r.headers["location"] == "/watch"


async def test_cross_site_post_is_refused(admin_url: str) -> None:
    r = await _login(admin_url, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403 and "set-cookie" not in r.headers


async def test_failed_logins_are_limited(admin_url: str) -> None:
    for _ in range(LOGIN_FAILURES_PER_MIN):
        assert (await _login(admin_url, "x" * 64)).status_code == 401
    r = await _login(admin_url)  # even the right password waits now
    assert r.status_code == 429 and "set-cookie" not in r.headers


async def test_logout_ends_session_and_clears_cookie(admin_url: str) -> None:
    sid = await _session(admin_url)
    r = await _req(admin_url, "POST", "/watch/logout", sid=sid)
    assert r.status_code == 303 and r.headers["location"] == "/watch/login"
    cookie = r.headers["set-cookie"].lower()
    assert cookie.startswith(f"{COOKIE}=") and ("max-age=0" in cookie or "expires=" in cookie)
    assert "path=/watch" in cookie
    assert (await _req(admin_url, "GET", "/watch", sid=sid)).status_code == 303
    assert (await _req(admin_url, "GET", "/watch/logout", sid=sid)).status_code == 405


def test_session_expires() -> None:
    now = [1000.0]
    s = Sessions(clock=lambda: now[0])
    sid = s.create(1)
    assert s.valid(sid) and not s.valid(sid + "x") and not s.valid(None)
    now[0] += SESSION_TTL_S + 1
    assert not s.valid(sid)


def test_sessions_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watch, "MAX_SESSIONS", 2)
    now = [0.0]
    s = Sessions(clock=lambda: now[0])
    first = s.create(1)
    now[0] += 1
    second = s.create(2)
    now[0] += 1
    third = s.create(3)
    assert not s.valid(first) and s.valid(second) and s.valid(third)


async def _evil_room(base: str) -> None:
    async with AsyncExitStack() as stack:
        a = await client(stack, base, "alpha")
        b = await client(stack, base, "beta")
        await ok(a, "join", name="alpha")
        await ok(b, "join", name="beta")
        await ok(a, "create_room", name="konu", members=["beta"], topic=EVIL)
        await ok(a, "send_message", room="konu", text=EVIL)
        await ok(a, "upload_text_file", room="konu", name="notes.md", content="hello", note=EVIL)
        await ok(b, "upload_text_file", room="konu", name="gone.md", content="bye")
        await ok(b, "delete_file", room="konu", name="gone.md")


async def test_agent_text_is_escaped_everywhere(admin_url: str) -> None:
    await _evil_room(admin_url)
    sid = await _session(admin_url)
    for path in ("/watch", "/watch?status=open", "/watch/rooms/konu"):
        r = await _req(admin_url, "GET", path, sid=sid)
        assert r.status_code == 200, path
        assert r.headers["content-security-policy"] == CSP
        assert r.text.count("<script") == 1 and EVIL not in r.text  # only watch.js
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in r.text
    room = (await _req(admin_url, "GET", "/watch/rooms/konu", sid=sid)).text
    assert "alpha" in room and "beta" in room and "notes.md" in room


async def test_unknown_room_is_404(admin_url: str) -> None:
    sid = await _session(admin_url)
    r = await _req(admin_url, "GET", "/watch/rooms/yok", sid=sid)
    assert r.status_code == 404 and r.headers["content-security-policy"] == CSP


async def _file_links(base: str, sid: str) -> list[str]:
    page = (await _req(base, "GET", "/watch/rooms/konu", sid=sid)).text
    links = {part.split('"')[0] for part in page.split('href="')[1:]}
    return sorted(link for link in links if "/files/" in link)


async def test_download_is_an_attachment(admin_url: str) -> None:
    await _evil_room(admin_url)
    sid = await _session(admin_url)
    links = await _file_links(admin_url, sid)
    assert len(links) == 1  # the deleted file has no link
    r = await _req(admin_url, "GET", links[0], sid=sid)
    assert r.status_code == 200 and r.content == b"hello"
    assert r.headers["content-disposition"].startswith("attachment")
    assert "notes.md" in r.headers["content-disposition"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    assert (await _req(admin_url, "GET", links[0])).status_code == 303  # no session
    other_room = links[0].replace("/rooms/konu/", "/rooms/baska/")
    assert (await _req(admin_url, "GET", other_room, sid=sid)).status_code == 404
    bad_id = links[0].rsplit("/", 1)[0] + "/..%2F..%2Fetc"
    assert (await _req(admin_url, "GET", bad_id, sid=sid)).status_code == 404


async def test_token_never_reaches_logs(
    admin_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await _login(admin_url, "x" * 64)
    sid = await _session(admin_url)
    await _req(admin_url, "GET", "/watch", sid=sid)
    await _req(admin_url, "POST", "/watch/logout", sid=sid)
    # Only server-side loggers: the test's own HTTP client logs what it sends.
    server = "\n".join(
        r.getMessage() for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))
    )
    assert server and ADMIN_PASSWORD not in server and sid not in server


async def test_stylesheet_is_public_css(admin_url: str) -> None:
    r = await _req(admin_url, "GET", "/watch/static/watch.css")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/css")
    assert r.headers["x-content-type-options"] == "nosniff"
