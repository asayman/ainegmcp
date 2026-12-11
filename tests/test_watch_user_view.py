"""Phase 4 task 14: users watch only rooms of their own agents (ADR-012)."""

from contextlib import AsyncExitStack

from conftest import server_db
from mcp_helpers import client, ok
from test_watch import _file_links, _req, _session
from test_watch_agents import _user
from test_watch_live import _open

from ainegmcp import db

KONU = "/watch/rooms/konu"


async def _own(base: str, owners: dict[str, str]) -> None:
    """Move agent names to users by username (the MCP helpers create them for `tester`)."""
    async with server_db(base).transaction() as c:
        for agent, username in owners.items():
            user = await db.get_user_by_name(c, username)
            assert user is not None
            await c.execute("UPDATE agents SET owner_id = ? WHERE name = ?", (user.id, agent))


async def _rooms(base: str) -> None:
    """`konu`: alpha + beta, with a file. `ozel`: gamma + delta."""
    async with AsyncExitStack() as stack:
        a = await client(stack, base, "alpha")
        b = await client(stack, base, "beta")
        g = await client(stack, base, "gamma")
        d = await client(stack, base, "delta")
        for c, name in ((a, "alpha"), (b, "beta"), (g, "gamma"), (d, "delta")):
            await ok(c, "join", name=name)
        await ok(a, "create_room", name="konu", members=["beta"], topic="ortak konu")
        await ok(a, "send_message", room="konu", text="merhaba")
        await ok(a, "upload_text_file", room="konu", name="notes.md", content="hello")
        await ok(g, "create_room", name="ozel", members=["delta"], topic="gizli konu")
        await ok(g, "send_message", room="ozel", text="sır")


async def _setup(base: str) -> dict[str, str]:
    """Users ayse (alpha), mehmet (beta), zeynep (gamma); delta stays with `tester`."""
    sids = {u: await _user(base, u) for u in ("ayse", "mehmet", "zeynep")}
    await _rooms(base)
    await _own(base, {"alpha": "ayse", "beta": "mehmet", "gamma": "zeynep"})
    return sids


async def _sse_status(base: str, sid: str, path: str = KONU + "/events") -> int:
    try:
        async with _open(base, sid, path):
            return 200
    except AssertionError:
        r = await _req(base, "GET", path, sid=sid)
        return r.status_code


async def test_cross_user_room_visible_to_both(admin_url: str) -> None:
    sids = await _setup(admin_url)
    admin = await _session(admin_url)
    links = await _file_links(admin_url, admin)
    assert len(links) == 1
    for username in ("ayse", "mehmet"):
        sid = sids[username]
        rooms = await _req(admin_url, "GET", "/watch", sid=sid)
        assert rooms.status_code == 200
        assert "konu" in rooms.text and "ozel" not in rooms.text, username
        page = await _req(admin_url, "GET", KONU, sid=sid)
        assert page.status_code == 200 and "merhaba" in page.text
        assert await _file_links(admin_url, sid) == links
        r = await _req(admin_url, "GET", links[0], sid=sid)
        assert r.status_code == 200 and r.content == b"hello"
        assert await _sse_status(admin_url, sid) == 200


async def test_third_user_gets_404(admin_url: str) -> None:
    sids = await _setup(admin_url)
    links = await _file_links(admin_url, await _session(admin_url))
    sid = sids["zeynep"]
    rooms = await _req(admin_url, "GET", "/watch", sid=sid)
    assert "ozel" in rooms.text and "/watch/rooms/konu" not in rooms.text
    for path in (KONU, links[0]):
        r = await _req(admin_url, "GET", path, sid=sid)
        assert r.status_code == 404, path
        assert "merhaba" not in r.text and r.content != b"hello"
    assert await _sse_status(admin_url, sid) == 404
    # Same answer as a room that does not exist: existence is not told.
    missing = await _req(admin_url, "GET", "/watch/rooms/yok", sid=sid)
    assert missing.status_code == 404
    assert (await _sse_status(admin_url, sid, "/watch/rooms/yok/events")) == 404
    # And ayse cannot see zeynep's room.
    assert (await _req(admin_url, "GET", "/watch/rooms/ozel", sid=sids["ayse"])).status_code == 404


async def test_room_stays_visible_after_revoke(admin_url: str) -> None:
    sids = await _setup(admin_url)
    r = await _req(admin_url, "POST", "/watch/agents/alpha/revoke", sid=sids["ayse"])
    assert r.status_code == 200 and "iptal edildi" in r.text
    assert (await _req(admin_url, "GET", KONU, sid=sids["ayse"])).status_code == 200
    rooms = await _req(admin_url, "GET", "/watch", sid=sids["ayse"])
    assert "/watch/rooms/konu" in rooms.text


async def test_user_without_agents_sees_no_room(admin_url: str) -> None:
    await _setup(admin_url)
    sid = await _user(admin_url, "bos")
    rooms = await _req(admin_url, "GET", "/watch", sid=sid)
    assert rooms.status_code == 200
    assert "/watch/rooms/" not in rooms.text and "/watch/agents" in rooms.text


async def test_admin_still_sees_every_room(admin_url: str) -> None:
    await _setup(admin_url)
    admin = await _session(admin_url)
    rooms = await _req(admin_url, "GET", "/watch", sid=admin)
    assert "/watch/rooms/konu" in rooms.text and "/watch/rooms/ozel" in rooms.text
    for path in (KONU, "/watch/rooms/ozel"):
        assert (await _req(admin_url, "GET", path, sid=admin)).status_code == 200
    assert await _sse_status(admin_url, admin) == 200


async def test_disabled_user_loses_view(admin_url: str) -> None:
    sids = await _setup(admin_url)
    async with server_db(admin_url).read() as c:
        user = await db.get_user_by_name(c, "ayse")
    assert user is not None
    admin = await _session(admin_url)
    await _req(admin_url, "POST", f"/watch/admin/users/{user.id}/disable", sid=admin)
    r = await _req(admin_url, "GET", KONU, sid=sids["ayse"])
    assert r.status_code == 303
    assert await _sse_status(admin_url, sids["ayse"]) == 401
