"""Phase 4 task 12: invite and reset links, user login, Origin check, disabling (ADR-012)."""

import re
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from conftest import agent_token, server_db
from test_watch import ORIGIN, _req, _session

from ainegmcp import accounts, db
from ainegmcp.app import mask_ticket
from ainegmcp.watch import COOKIE, LOGIN_FAILURES_PER_MIN

PASSWORD = "correct horse battery"
LINK_RE = re.compile(r'value="(http://localhost:8000/watch/join/[A-Za-z0-9_-]+)"')


async def _admin_link(base: str, path: str = "/watch/admin/invites") -> str:
    """Admin makes a link; returns its path (/watch/join/<token>)."""
    r = await _req(base, "POST", path, sid=await _session(base))
    assert r.status_code == 200, r.text
    found = LINK_RE.findall(r.text)
    assert len(found) == 1
    return found[0].removeprefix(ORIGIN)


async def _register(base: str, link: str, username: str = "ayse", password: str = PASSWORD):
    return await _req(
        base, "POST", link,
        data={"username": username, "password": password, "password_confirm": password},
    )


async def _user_login(base: str, username: str = "ayse", password: str = PASSWORD, **kw):
    return await _req(
        base, "POST", "/watch/login", data={"username": username, "password": password}, **kw
    )


async def _user_id(base: str, username: str) -> int:
    async with server_db(base).read() as c:
        user = await db.get_user_by_name(c, username)
    assert user is not None
    return user.id


# --- invite links ---------------------------------------------------------------


async def test_invite_link_registers_once(admin_url: str) -> None:
    link = await _admin_link(admin_url)
    r = await _req(admin_url, "GET", link)
    assert r.status_code == 200 and 'name="password_confirm"' in r.text
    r = await _register(admin_url, link)
    assert r.status_code == 303 and r.headers["location"] == "/watch"
    sid = r.cookies.get(COOKIE)
    home = await _req(admin_url, "GET", "/watch", sid=sid)
    assert home.status_code == 200 and 'href="/watch/agents"' in home.text
    # The link is used up.
    assert (await _req(admin_url, "GET", link)).status_code == 410
    assert (await _register(admin_url, link, "mert")).status_code == 410


async def test_invite_link_stores_only_hash(admin_url: str) -> None:
    link = await _admin_link(admin_url)
    token = link.removeprefix("/watch/join/")
    async with server_db(admin_url).read() as c:
        rows = await db._all(c, "SELECT * FROM invites")
    assert len(rows) == 1 and rows[0]["token_hash"] == accounts.token_hash(token)
    assert all(token not in str(v) for v in tuple(rows[0]))


async def test_expired_and_unknown_links_are_refused(admin_url: str) -> None:
    link = await _admin_link(admin_url)
    past = db.stamp(datetime.now(UTC) - timedelta(seconds=1))
    async with server_db(admin_url).transaction() as c:
        await c.execute("UPDATE invites SET expires_at = ?", (past,))
    assert (await _req(admin_url, "GET", link)).status_code == 410
    assert (await _register(admin_url, link)).status_code == 410
    assert (await _req(admin_url, "GET", "/watch/join/made-up")).status_code == 410


@pytest.mark.parametrize(
    ("username", "password", "confirm"),
    [
        ("ayse", "short-pass", "short-pass"),
        ("ayse", PASSWORD, PASSWORD + "x"),
        ("Bad Name", PASSWORD, PASSWORD),
        ("a", PASSWORD, PASSWORD),
    ],
)
async def test_bad_registration_keeps_the_link(
    admin_url: str, username: str, password: str, confirm: str
) -> None:
    link = await _admin_link(admin_url)
    r = await _req(
        admin_url, "POST", link,
        data={"username": username, "password": password, "password_confirm": confirm},
    )
    assert r.status_code == 400 and 'role="alert"' in r.text
    assert COOKIE not in r.cookies
    assert (await _register(admin_url, link)).status_code == 303


async def test_taken_username_is_refused(admin_url: str) -> None:
    assert (await _register(admin_url, await _admin_link(admin_url))).status_code == 303
    link = await _admin_link(admin_url)
    r = await _register(admin_url, link)
    assert r.status_code == 400 and "alınmış" in r.text
    assert (await _register(admin_url, link, "mert")).status_code == 303


async def test_link_token_stays_out_of_the_access_log() -> None:
    assert mask_ticket("/watch/join/abcDEF_123-x") == "/watch/join/***"
    assert mask_ticket("/watch/join/abc?x=1") == "/watch/join/***?x=1"
    assert mask_ticket("/watch/rooms/join") == "/watch/rooms/join"


# --- user login -----------------------------------------------------------------


async def test_user_login_right_and_wrong_password(admin_url: str) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    r = await _user_login(admin_url, password="wrong password!!")
    assert r.status_code == 401 and COOKIE not in r.cookies
    assert (await _user_login(admin_url, username="nobody")).status_code == 401
    r = await _user_login(admin_url)
    assert r.status_code == 303 and r.cookies.get(COOKIE)


async def test_user_session_is_not_admin(admin_url: str) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    sid = (await _user_login(admin_url)).cookies.get(COOKIE)
    assert (await _req(admin_url, "GET", "/watch/admin", sid=sid)).status_code == 404
    r = await _req(admin_url, "POST", "/watch/admin/invites", sid=sid)
    assert r.status_code == 404
    # A user with no agents sees no room (task 14).
    r = await _req(admin_url, "GET", "/watch/rooms/lobby", sid=sid)
    assert r.status_code == 404
    r = await _req(admin_url, "GET", "/watch/rooms/lobby/events", sid=sid)
    assert r.status_code == 404


async def test_login_rate_limit_per_username(
    admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    for _ in range(LOGIN_FAILURES_PER_MIN):
        assert (await _user_login(admin_url, password="wrong password!!")).status_code == 401
    r = await _user_login(admin_url)
    assert r.status_code == 429 and COOKIE not in r.cookies


# --- Origin ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": "http://localhost:8001"},
        {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    ],
)
async def test_foreign_origin_post_is_refused(admin_url: str, headers: dict[str, str]) -> None:
    sid = await _session(admin_url)
    link = await _admin_link(admin_url)
    for path, data in (
        ("/watch/login", {"username": "ayse", "password": PASSWORD}),
        ("/watch/login", {"token": "x" * 64}),
        ("/watch/admin/invites", {}),
        (link, {"username": "ayse", "password": PASSWORD, "password_confirm": PASSWORD}),
        ("/watch/logout", {}),
    ):
        r = await _req(admin_url, "POST", path, sid=sid, data=data, headers=headers)
        assert r.status_code == 403, path
    # Nothing happened: the link is unused and the admin session lives.
    assert (await _req(admin_url, "GET", link)).status_code == 200
    assert (await _req(admin_url, "GET", "/watch", sid=sid)).status_code == 200


async def test_post_without_origin_is_refused(admin_url: str) -> None:
    async with httpx2.AsyncClient(base_url=admin_url) as http:
        r = await http.post("/watch/login", data={"username": "ayse", "password": PASSWORD})
    assert r.status_code == 403


# --- reset and disable ----------------------------------------------------------


async def test_reset_link_sets_new_password(admin_url: str) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    old_sid = (await _user_login(admin_url)).cookies.get(COOKIE)
    uid = await _user_id(admin_url, "ayse")
    link = await _admin_link(admin_url, f"/watch/admin/users/{uid}/reset")
    page = await _req(admin_url, "GET", link)
    assert page.status_code == 200 and "ayse" in page.text and 'name="username"' not in page.text
    new = "a brand new long password"
    r = await _req(admin_url, "POST", link, data={"password": new, "password_confirm": new})
    assert r.status_code == 303
    assert (await _user_login(admin_url)).status_code == 401
    assert (await _user_login(admin_url, password=new)).status_code == 303
    # The old session ended; the link is used.
    assert (await _req(admin_url, "GET", "/watch", sid=old_sid)).status_code == 303
    assert (await _req(admin_url, "GET", link)).status_code == 410


async def test_disabled_user_cannot_sign_in_and_tokens_stop(admin_url: str) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    sid = (await _user_login(admin_url)).cookies.get(COOKIE)
    uid = await _user_id(admin_url, "ayse")
    token = await agent_token(admin_url, "ayse-cc", owner="ayse")
    mcp_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
    }
    init = {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                   "clientInfo": {"name": "t", "version": "0"}},
    }
    async with httpx2.AsyncClient(base_url=admin_url) as http:
        assert (await http.post("/mcp", json=init, headers=mcp_headers)).status_code == 200
    r = await _req(admin_url, "POST", f"/watch/admin/users/{uid}/disable", sid=await _session(admin_url))
    assert r.status_code == 200 and "kapatıldı" in r.text
    assert (await _user_login(admin_url)).status_code == 401
    assert (await _req(admin_url, "GET", "/watch", sid=sid)).status_code == 303
    async with httpx2.AsyncClient(base_url=admin_url) as http:
        assert (await http.post("/mcp", json=init, headers=mcp_headers)).status_code == 401
    # No reset link for a disabled account.
    r = await _req(admin_url, "POST", f"/watch/admin/users/{uid}/reset", sid=await _session(admin_url))
    assert r.status_code == 409 and not LINK_RE.search(r.text)


async def test_admin_page_lists_users(admin_url: str) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    await agent_token(admin_url, "ayse-cc", owner="ayse")
    r = await _req(admin_url, "GET", "/watch/admin", sid=await _session(admin_url))
    assert r.status_code == 200 and "ayse" in r.text
    assert (await _req(admin_url, "GET", "/watch/admin")).status_code == 303
