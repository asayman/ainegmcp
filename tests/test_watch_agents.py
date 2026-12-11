"""Phase 4 task 13: agent names and tokens on /watch/agents, admin assignment (ADR-012)."""

import re

import httpx2
from conftest import server_db
from test_auth import MCP_HEADERS, INIT
from test_watch import _req, _session
from test_watch_accounts import _admin_link, _register, _user_id

from ainegmcp import db
from ainegmcp.service import MAX_AGENTS_PER_USER
from ainegmcp.watch import COOKIE

TOKEN_RE = re.compile(r'value="(aineg_[A-Za-z0-9_-]+)"')


async def _user(base: str, username: str = "ayse") -> str:
    """Register `username` through an invite link; returns the session id."""
    r = await _register(base, await _admin_link(base), username=username)
    assert r.status_code == 303, r.text
    sid = r.cookies.get(COOKIE)
    assert sid
    return sid


async def _add(base: str, sid: str, name: str) -> httpx2.Response:
    return await _req(base, "POST", "/watch/agents", sid=sid, data={"name": name})


async def _token(base: str, sid: str, name: str) -> str:
    r = await _req(base, "POST", f"/watch/agents/{name}/token", sid=sid)
    assert r.status_code == 200, r.text
    found = TOKEN_RE.findall(r.text)
    assert len(found) == 1
    return found[0]


async def _mcp_status(base: str, token: str) -> int:
    async with httpx2.AsyncClient(base_url=base) as http:
        r = await http.post(
            "/mcp", json=INIT, headers={**MCP_HEADERS, "Authorization": f"Bearer {token}"}
        )
    return r.status_code


async def test_add_name_and_token_once(admin_url: str) -> None:
    sid = await _user(admin_url)
    r = await _add(admin_url, sid, "ayse-claude")
    assert r.status_code == 200 and "ayse-claude" in r.text
    token = await _token(admin_url, sid, "ayse-claude")
    assert token.startswith("aineg_")
    assert await _mcp_status(admin_url, token) == 200
    # The token is shown only in the response that made it.
    page = await _req(admin_url, "GET", "/watch/agents", sid=sid)
    assert page.status_code == 200 and "ayse-claude" in page.text
    assert token not in page.text and not TOKEN_RE.search(page.text)
    assert page.headers["cache-control"] == "no-store"
    # The database keeps only the hash.
    async with server_db(admin_url).read() as c:
        live = await db.live_agent_token(c, "ayse-claude")
    assert live is not None and token not in live.token_hash


async def test_rotation_revokes_old_token(admin_url: str) -> None:
    sid = await _user(admin_url)
    await _add(admin_url, sid, "ayse-claude")
    old = await _token(admin_url, sid, "ayse-claude")
    new = await _token(admin_url, sid, "ayse-claude")
    assert old != new
    assert await _mcp_status(admin_url, old) == 401
    assert await _mcp_status(admin_url, new) == 200


async def test_revoke(admin_url: str) -> None:
    sid = await _user(admin_url)
    await _add(admin_url, sid, "ayse-claude")
    token = await _token(admin_url, sid, "ayse-claude")
    r = await _req(admin_url, "POST", "/watch/agents/ayse-claude/revoke", sid=sid)
    assert r.status_code == 200 and "iptal edildi" in r.text
    assert await _mcp_status(admin_url, token) == 401
    r = await _req(admin_url, "POST", "/watch/agents/ayse-claude/revoke", sid=sid)
    assert r.status_code == 200 and "geçerli token yok" in r.text


async def test_name_of_other_user_or_unowned_is_refused(admin_url: str) -> None:
    ayse = await _user(admin_url, "ayse")
    mehmet = await _user(admin_url, "mehmet")
    await _add(admin_url, ayse, "ortak")
    async with server_db(admin_url).transaction() as c:
        await db.upsert_agent(c, "eski")  # registered before accounts: no owner
    for name in ("ortak", "eski", "system"):
        r = await _add(admin_url, mehmet, name)
        assert r.status_code == 400 and "Bu ad alınmış" in r.text, name
    # Nor can mehmet make or revoke a token for ayse's or the unowned name.
    for name in ("ortak", "eski", "yok"):
        for action in ("token", "revoke"):
            r = await _req(admin_url, "POST", f"/watch/agents/{name}/{action}", sid=mehmet)
            assert r.status_code == 404 and not TOKEN_RE.search(r.text), (name, action)
    async with server_db(admin_url).read() as c:
        assert await db.live_agent_token(c, "ortak") is None
        assert (await db.get_agent(c, "eski")).owner_id is None  # type: ignore[union-attr]


async def test_invalid_name(admin_url: str) -> None:
    sid = await _user(admin_url)
    for name in ("", "A", "1abc", "a" * 33, "a b"):
        r = await _add(admin_url, sid, name)
        assert r.status_code == 400 and "kurala uymuyor" in r.text, name


async def test_eleventh_agent_is_refused(admin_url: str) -> None:
    sid = await _user(admin_url)
    for i in range(MAX_AGENTS_PER_USER):
        assert (await _add(admin_url, sid, f"ajan{i}")).status_code == 200
    r = await _add(admin_url, sid, "ajan-fazla")
    assert r.status_code == 400 and f"En çok {MAX_AGENTS_PER_USER}" in r.text
    async with server_db(admin_url).read() as c:
        assert await db.get_agent(c, "ajan-fazla") is None


async def test_access_rules(admin_url: str) -> None:
    assert (await _req(admin_url, "GET", "/watch/agents")).headers["location"] == "/watch/login"
    r = await _req(admin_url, "POST", "/watch/agents", data={"name": "x1"})
    assert r.status_code == 303
    admin = await _session(admin_url)
    assert (await _req(admin_url, "GET", "/watch/agents", sid=admin)).status_code == 404
    sid = await _user(admin_url)
    foreign = {"Origin": "https://evil.example"}
    r = await _req(admin_url, "POST", "/watch/agents", sid=sid, data={"name": "x1"}, headers=foreign)
    assert r.status_code == 403
    await _add(admin_url, sid, "x1")
    r = await _req(admin_url, "POST", "/watch/agents/x1/token", sid=sid, headers=foreign)
    assert r.status_code == 403 and not TOKEN_RE.search(r.text)
    r = await _req(admin_url, "POST", "/watch/agents/x1/other", sid=sid)
    assert r.status_code == 404


async def test_disabled_user_tokens_stop(admin_url: str) -> None:
    sid = await _user(admin_url)
    await _add(admin_url, sid, "ayse-claude")
    token = await _token(admin_url, sid, "ayse-claude")
    uid = await _user_id(admin_url, "ayse")
    admin = await _session(admin_url)
    r = await _req(admin_url, "POST", f"/watch/admin/users/{uid}/disable", sid=admin)
    assert r.status_code == 200
    assert await _mcp_status(admin_url, token) == 401
    assert (await _req(admin_url, "GET", "/watch/agents", sid=sid)).status_code == 303


async def test_admin_assigns_unowned_name(admin_url: str) -> None:
    await _user(admin_url, "ayse")
    sid = await _user(admin_url, "mehmet")
    uid = await _user_id(admin_url, "mehmet")
    async with server_db(admin_url).transaction() as c:
        await db.upsert_agent(c, "eski")
    admin = await _session(admin_url)
    page = await _req(admin_url, "GET", "/watch/admin", sid=admin)
    assert 'name="user_id"' in page.text and ">eski<" in page.text
    r = await _req(admin_url, "POST", "/watch/admin/agents", sid=admin,
                   data={"name": "eski", "user_id": str(uid)})
    assert r.status_code == 200 and "mehmet kullanıcısına atandı" in r.text
    # Assigned once: a second assignment fails, the name stays with mehmet.
    other = await _user_id(admin_url, "ayse")
    r = await _req(admin_url, "POST", "/watch/admin/agents", sid=admin,
                   data={"name": "eski", "user_id": str(other)})
    assert r.status_code == 409
    for bad in ({"name": "system", "user_id": str(uid)}, {"name": "x", "user_id": "abc"}):
        r = await _req(admin_url, "POST", "/watch/admin/agents", sid=admin, data=bad)
        assert r.status_code == 409
    # mehmet now owns it and can make a token.
    token = await _token(admin_url, sid, "eski")
    assert await _mcp_status(admin_url, token) == 200
    # A user cannot assign.
    r = await _req(admin_url, "POST", "/watch/admin/agents", sid=sid,
                   data={"name": "eski", "user_id": str(uid)})
    assert r.status_code == 404
