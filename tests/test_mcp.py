"""MCP layer (Phase 1, task 7) over real HTTP: uvicorn on a free local port."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import httpx2
import pytest
import uvicorn
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from ainegmcp.app import create_app
from ainegmcp.config import load_settings

TOKEN = "t" * 64


@pytest.fixture
async def base_url(tmp_path: Path) -> AsyncIterator[str]:
    settings = load_settings(
        access_token=TOKEN,
        public_url="http://localhost:8000",
        db_path=tmp_path / "test.db",
        wait_max_s=3,
    )
    config = uvicorn.Config(
        create_app(settings), host="127.0.0.1", port=0, log_level="warning", lifespan="on"
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    for _ in range(500):
        if server.started:
            break
        await asyncio.sleep(0.01)
    assert server.started
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 10)


async def _client(stack: AsyncExitStack, base: str, **headers: str) -> Client:
    http = await stack.enter_async_context(httpx2.AsyncClient(headers=headers, timeout=30))
    transport = streamable_http_client(f"{base}/mcp", http_client=http)
    return await stack.enter_async_context(Client(transport, mode="auto"))


async def _call(client: Client, tool: str, **args: Any) -> tuple[bool, Any]:
    result = await client.call_tool(tool, args)
    text = result.content[0].text  # type: ignore[union-attr]
    return bool(result.is_error), json.loads(text)


async def _ok(client: Client, tool: str, **args: Any) -> Any:
    is_error, body = await _call(client, tool, **args)
    assert not is_error, body
    return body


async def _err(client: Client, tool: str, **args: Any) -> str:
    is_error, body = await _call(client, tool, **args)
    assert is_error, body
    return body["code"]


async def test_healthz(base_url: str) -> None:
    async with httpx2.AsyncClient() as http:
        r = await http.get(f"{base_url}/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_all_tools_listed(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url)
        names = {t.name for t in (await c.list_tools()).tools}
    assert names == {
        "join", "list_agents", "send_message", "wait_for_messages", "read_history",
        "leave", "list_rooms", "create_room", "close_room",
    }


async def test_auto_mode_falls_back_to_session(base_url: str) -> None:
    """The 2026-07-28 probe is refused; the client uses the initialize handshake."""
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url)
        assert c.session.initialize_result is not None
        assert c.session.discover_result is None


async def test_modern_request_gets_unsupported_version(base_url: str) -> None:
    body = {"jsonrpc": "2.0", "id": 7, "method": "server/discover", "params": {}}
    headers = {"MCP-Protocol-Version": "2026-07-28", "Accept": "application/json, text/event-stream"}
    async with httpx2.AsyncClient() as http:
        r = await http.post(f"{base_url}/mcp", json=body, headers=headers)
    assert r.status_code == 400
    err = r.json()
    assert err["id"] == 7 and err["error"]["code"] == -32022
    assert "2026-07-28" not in err["error"]["data"]["supported"]


async def test_tools_need_join(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url)
        assert await _err(c, "list_rooms") == "NOT_JOINED"
        assert (await _ok(c, "join", name="alpha"))["rooms"] == ["lobby"]
        assert await _ok(c, "list_rooms")


async def test_agent_name_header_joins(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url, **{"X-Agent-Name": "alpha"})
        rooms = await _ok(c, "list_rooms")
        assert [r["name"] for r in rooms] == ["lobby"]
        agents = await _ok(c, "list_agents")
        assert "alpha" in [a["name"] for a in agents]


async def test_two_agents_talk_and_close(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await _client(stack, base_url)
        b = await _client(stack, base_url)
        await _ok(a, "join", name="alpha")
        await _ok(b, "join", name="beta")
        await _ok(a, "create_room", name="konu", members=["beta"], topic="test")

        assert await _err(b, "send_message", room="konu", text="me first") == "NOT_YOUR_TURN"
        await _ok(b, "wait_for_messages", room="konu", timeout_s=0)  # drain the invite

        waiter = asyncio.create_task(_ok(b, "wait_for_messages", room="konu", timeout_s=3))
        await asyncio.sleep(0.2)
        await _ok(a, "send_message", room="konu", text="X?")
        got = await asyncio.wait_for(waiter, 5)
        assert [m["text"] for m in got["messages"]] == ["X?"]
        assert got["rooms"]["konu"]["your_turn"] is True

        await _ok(b, "send_message", room="konu", text="Like this.")
        await _ok(
            a, "send_message", room="konu", text="Thanks.", intent="PROPOSE_CLOSE", summary="X done"
        )
        out = await _ok(b, "send_message", room="konu", text="Bye.", intent="ACCEPT_CLOSE")
        assert out["room_status"] == "closed" and out["closed_reason"] == "agreed"
        assert await _err(a, "send_message", room="konu", text="!") == "ROOM_CLOSED"


async def test_bad_intent_is_rejected(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url)
        await _ok(c, "join", name="alpha")
        result = await c.call_tool("send_message", {"text": "x", "intent": "DONE"})
        assert result.is_error


async def test_long_wait_returns(base_url: str) -> None:
    """The full wait (capped at 3 s here) returns over SSE without a dropped call."""
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url)
        await _ok(c, "join", name="alpha")
        got = await asyncio.wait_for(_ok(c, "wait_for_messages", timeout_s=60), 10)
        assert got["timed_out"] is True
