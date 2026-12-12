"""Admin watch page, live (Phase 4, task 5): SSE at /watch/rooms/<room>/events."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import ADMIN_PASSWORD, ADMIN_TOKEN, ADMIN_USER, create_admin, serve

ORIGIN = "http://localhost:8000"  # conftest public_url
from mcp_helpers import client, ok

from ainegmcp import watch
from ainegmcp.watch import COOKIE

EVIL = "<script>alert(1)</script>"
EVENTS = "/watch/rooms/konu/events"


@pytest.fixture
async def live(tmp_path: Path) -> AsyncIterator[tuple[str, Any]]:
    apps: list[Any] = []
    async with serve(tmp_path, apps=apps, admin_token=ADMIN_TOKEN) as url:
        await create_admin(url)
        yield url, apps[0]


async def _session(base: str) -> str:
    async with httpx2.AsyncClient(base_url=base) as http:
        r = await http.post(
            "/watch/login",
            data={"username": ADMIN_USER, "password": ADMIN_PASSWORD},
            headers={"Origin": ORIGIN},
        )
    assert r.status_code == 303
    return r.cookies[COOKIE]


async def _room(stack: AsyncExitStack, base: str) -> tuple[Any, Any]:
    a = await client(stack, base, "alpha")
    b = await client(stack, base, "beta")
    await ok(a, "join", name="alpha")
    await ok(b, "join", name="beta")
    await ok(a, "create_room", name="konu", members=["beta"], topic="test")
    return a, b


class Stream:
    """Reads SSE frames from an open response."""

    def __init__(self, response: httpx2.Response) -> None:
        self.response = response
        self.lines = response.aiter_lines()

    async def frame(self, timeout: float = 5) -> dict[str, Any]:
        """Next frame: {"event", "id", "data"} or {"comment"} or {"retry"}."""
        frame: dict[str, Any] = {}
        async def read() -> dict[str, Any]:
            async for line in self.lines:
                if line == "":
                    if frame:
                        return frame
                    continue
                if line.startswith(":"):
                    return {"comment": line[1:].strip()}
                key, _, value = line.partition(": ")
                frame[key] = json.loads(value) if key == "data" else value
            return {"end": True}
        return await asyncio.wait_for(read(), timeout)

    async def event(self, name: str, timeout: float = 5) -> dict[str, Any]:
        while True:
            f = await self.frame(timeout)
            if f.get("end"):
                raise AssertionError(f"stream ended before {name}")
            if f.get("event") == name:
                return f


@asynccontextmanager
async def _open(
    base: str, sid: str, path: str = EVENTS, **headers: str
) -> AsyncIterator[Stream]:
    async with httpx2.AsyncClient(base_url=base, timeout=10) as http:
        cookie = {"Cookie": f"{COOKIE}={sid}", **headers}
        async with http.stream("GET", path, headers=cookie) as r:
            assert r.status_code == 200, await r.aread()
            assert r.headers["content-type"].startswith("text/event-stream")
            assert r.headers["cache-control"] == "no-store"
            yield Stream(r)


async def _get(base: str, path: str, sid: str | None = None) -> httpx2.Response:
    headers = {"Cookie": f"{COOKIE}={sid}"} if sid else {}
    async with httpx2.AsyncClient(base_url=base) as http:
        return await http.get(path, headers=headers)


async def _until(check: Any, timeout: float = 3) -> None:
    for _ in range(int(timeout / 0.05)):
        if check():
            return
        await asyncio.sleep(0.05)
    assert check()


async def test_events_need_session_and_room(live: tuple[str, Any]) -> None:
    url, _ = live
    assert (await _get(url, EVENTS)).status_code == 401
    sid = await _session(url)
    assert (await _get(url, EVENTS, sid)).status_code == 404


async def test_events_without_admin_token_need_session(base_url: str) -> None:
    assert (await _get(base_url, EVENTS)).status_code == 401  # mounted (ADR-013)


async def test_new_message_arrives_as_event(live: tuple[str, Any]) -> None:
    url, app = live
    async with AsyncExitStack() as stack:
        a, b = await _room(stack, url)
        await ok(a, "send_message", room="konu", text="first")
        sid = await _session(url)
        async with _open(url, sid) as s:
            assert (await s.frame()) == {"retry": "3000"}
            first = await s.event("message")
            assert "first" in first["data"]["html"]
            assert first["id"] == str(first["data"]["seq"])
            room = await s.event("room")
            assert room["data"]["status"] == "open"
            assert 'id="room-state"' in room["data"]["state"]
            assert 'id="room-aside"' in room["data"]["aside"]
            await ok(b, "send_message", room="konu", text=EVIL)
            got = await s.event("message")
            assert got["data"]["seq"] > first["data"]["seq"]
            assert EVIL not in got["data"]["html"] and "&lt;script&gt;" in got["data"]["html"]
            assert f'id="m-{got["data"]["seq"]}"' in got["data"]["html"]
            assert (await s.event("room"))["data"]["status"] == "open"


async def test_resume_skips_seen_messages(live: tuple[str, Any]) -> None:
    url, _ = live
    async with AsyncExitStack() as stack:
        a, b = await _room(stack, url)
        await ok(a, "send_message", room="konu", text="one")
        await ok(b, "send_message", room="konu", text="two")
        sid = await _session(url)
        async with _open(url, sid) as s:
            seqs = []
            while True:
                f = await s.frame()
                if f.get("event") == "room":
                    break
                if f.get("event") == "message":
                    seqs.append(f["data"]["seq"])
        last = seqs[-1]
        for kw in ({"path": f"{EVENTS}?after={last - 1}"}, {"Last-Event-ID": str(last - 1)}):
            async with _open(url, sid, **kw) as s:
                f = await s.event("message")
                assert f["data"]["seq"] == last and "two" in f["data"]["html"]
                assert (await s.frame()).get("event") == "room"


async def test_stream_ends_when_room_closes(live: tuple[str, Any]) -> None:
    url, _ = live
    async with AsyncExitStack() as stack:
        a, b = await _room(stack, url)
        await ok(a, "send_message", room="konu", text="X?")
        sid = await _session(url)
        async with _open(url, sid) as s:
            await s.event("room")
            await ok(b, "send_message", room="konu", text="Done.", intent="PROPOSE_CLOSE",
                     summary="X done")
            await ok(a, "send_message", room="konu", text="Bye.", intent="ACCEPT_CLOSE")
            while True:
                f = await s.event("room")
                if f["data"]["status"] == "closed":
                    break
            assert (await s.frame()) == {"end": True}


async def test_disconnect_frees_the_wait(live: tuple[str, Any]) -> None:
    url, app = live
    hub = app.state.runtime.get_service().hub
    w = app.state.watch
    async with AsyncExitStack() as stack:
        await _room(stack, url)
        sid = await _session(url)
        async with _open(url, sid) as s:
            await s.event("room")
            await _until(lambda: hub.waiters("konu") == 1)
            assert w.streams == 1
        await _until(lambda: hub.waiters("konu") == 0 and w.streams == 0)


async def test_ping_and_logout_end(live: tuple[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watch, "PING_S", 0.2)
    url, app = live
    async with AsyncExitStack() as stack:
        await _room(stack, url)
        sid = await _session(url)
        async with _open(url, sid) as s:
            await s.event("room")
            assert (await s.frame()) == {"comment": "ping"}
            async with httpx2.AsyncClient(base_url=url) as http:
                await http.post(
                    "/watch/logout", headers={"Cookie": f"{COOKIE}={sid}", "Origin": ORIGIN}
                )
            while (f := await s.frame()) != {"end": True}:
                assert f == {"comment": "ping"}
        await _until(lambda: app.state.watch.streams == 0)


async def test_stream_has_a_time_limit(
    live: tuple[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(watch, "STREAM_MAX_S", 0.3)
    url, _ = live
    async with AsyncExitStack() as stack:
        await _room(stack, url)
        sid = await _session(url)
        async with _open(url, sid) as s:
            await s.event("room")
            while (f := await s.frame()) != {"end": True}:
                assert f == {"comment": "ping"}


async def test_stream_count_is_capped(
    live: tuple[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(watch, "MAX_STREAMS", 1)
    url, _ = live
    async with AsyncExitStack() as stack:
        await _room(stack, url)
        sid = await _session(url)
        async with _open(url, sid) as s:
            await s.event("room")
            assert (await _get(url, EVENTS, sid)).status_code == 503


async def test_room_page_wires_the_script(live: tuple[str, Any]) -> None:
    url, _ = live
    async with AsyncExitStack() as stack:
        await _room(stack, url)
        sid = await _session(url)
        page = await _get(url, "/watch/rooms/konu", sid)
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert '<script src="/watch/static/watch.js" defer></script>' in page.text
    assert f'data-events="{EVENTS}"' in page.text
    js = await _get(url, "/watch/static/watch.js")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert (await _get(url, "/watch/static/other.js")).status_code == 404
    assert (await _get(url, "/watch/static/..%2Fwatch.py")).status_code == 404
