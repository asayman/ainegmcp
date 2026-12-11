"""GET /metrics (Phase 4, task 3): admin-only server counts."""

import json
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from conftest import ADMIN_TOKEN
from mcp_helpers import auth, client, ok

from ainegmcp import db
from ainegmcp.db import Database
from ainegmcp.files import FileStore
from ainegmcp.hub import Hub
from ainegmcp.service import Limits, Service

ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
SECRET_TEXT = "secret-message-text"


async def _get(base: str, headers: dict[str, str] | None = None) -> httpx2.Response:
    async with httpx2.AsyncClient(base_url=base) as http:
        return await http.get("/metrics", headers=headers or {})


async def test_closed_without_admin_token(base_url: str) -> None:
    assert (await _get(base_url, await auth(base_url, "alpha"))).status_code == 404
    assert (await _get(base_url)).status_code == 401


@pytest.mark.parametrize("headers", [None, {"Authorization": f"Bearer {'x' * 64}"}])
async def test_no_or_wrong_token_is_401(admin_url: str, headers: dict[str, str] | None) -> None:
    r = await _get(admin_url, headers)
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHORIZED"


async def test_access_token_is_forbidden(admin_url: str) -> None:
    r = await _get(admin_url, await auth(admin_url, "alpha"))
    assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"


async def test_admin_gets_counts_without_text(admin_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await client(stack, admin_url, "alpha")
        b = await client(stack, admin_url, "beta")
        await ok(a, "join", name="alpha")
        await ok(b, "join", name="beta")
        await ok(a, "create_room", name="konu", members=["beta"], topic=SECRET_TEXT)
        await ok(a, "send_message", room="konu", text=SECRET_TEXT)
        await ok(a, "upload_text_file", room="konu", name="notes.md", content=SECRET_TEXT)
        r = await _get(admin_url, ADMIN)
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    m = r.json()
    assert m["rooms"] == {"open": 1, "closed": 0, "purged": 0}
    assert m["messages_24h"] == 2  # the text and the file message
    assert m["agents"]["total"] == 2 and m["agents"]["seen_24h"] == 2
    assert m["files"] == {"count": 1, "bytes": len(SECRET_TEXT)}
    assert m["disk"]["used_percent"] is not None
    assert m["last_cleanup_at"] is not None  # the sweeper runs cleanup at start
    raw = r.text
    for leak in (SECRET_TEXT, "alpha", "beta", "konu", "notes.md"):
        assert leak not in raw


async def test_counts_from_fixture(tmp_path: Path) -> None:
    d = await Database.open(tmp_path / "test.db")
    s = Service(
        d, Hub(), Limits(rate_per_min=100, disk_max_used=0.8),
        files=FileStore(tmp_path / "files"),
        disk_usage=lambda _p: (1000, 250),
    )
    await s.start()
    try:
        for i, name in enumerate(("alpha", "beta", "gamma")):
            await s.join(f"s-{i}", name)
        await s.create_room("s-0", "acik", members=["beta"])
        await s.create_room("s-0", "eski", members=["gamma"])
        await s.send_message("s-0", room="acik", text="one")
        await s.send_message("s-1", room="acik", text="two")
        await s.upload_text_file("s-0", "acik", "a.txt", "12345")
        await s.upload_text_file("s-0", "acik", "a.txt", "123")  # version 2
        await s.upload_text_file("s-0", "acik", "gone.txt", "xx")
        await s.delete_file("s-0", "acik", "gone.txt")
        await s.send_message("s-0", room="eski", text="old", intent="PROPOSE_CLOSE", summary="s")
        await s.send_message("s-2", room="eski", text="ok", intent="ACCEPT_CLOSE")
        old = db.stamp(datetime.now(UTC) - timedelta(days=2))
        async with s.db.transaction() as c:
            await c.execute("UPDATE messages SET created_at = ? WHERE room = 'eski'", (old,))
            await c.execute("UPDATE agents SET last_seen = ? WHERE name = 'gamma'", (old,))
        assert s.last_cleanup_at is None
        await s.cleanup()

        m = await s.metrics()
        assert m["rooms"] == {"open": 1, "closed": 1, "purged": 0}  # lobby is not counted
        # Agent messages of the last 24 h: two texts and three file messages.
        assert m["messages_24h"] == 5
        assert m["agents"]["total"] == 3 and m["agents"]["seen_24h"] == 2
        assert m["agents"]["online"] == 2  # gamma's last_seen is old
        assert m["files"] == {"count": 2, "bytes": 8}  # deleted file not counted
        assert m["disk"] == {
            "total_bytes": 1000, "used_bytes": 250, "used_percent": 25.0, "max_used_percent": 80,
        }
        assert m["last_cleanup_at"] == s.last_cleanup_at is not None
        json.dumps(m)  # plain JSON
    finally:
        await s.db.close()
