"""MCP layer (Phase 1, task 7) over real HTTP: uvicorn on a free local port."""

import asyncio
from contextlib import AsyncExitStack

import httpx2
from mcp_helpers import auth as _auth
from mcp_helpers import client as _client
from mcp_helpers import err as _err
from mcp_helpers import ok as _ok


async def test_healthz(base_url: str) -> None:
    async with httpx2.AsyncClient() as http:
        r = await http.get(f"{base_url}/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_all_tools_listed(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url, "alpha")
        names = {t.name for t in (await c.list_tools()).tools}
    assert names == {
        "join", "list_agents", "send_message", "wait_for_messages", "read_history",
        "leave", "list_rooms", "create_room", "close_room", "invite",
        "list_files", "upload_text_file", "request_upload", "read_file",
        "get_download_url", "delete_file",
    }


async def test_auto_mode_falls_back_to_session(base_url: str) -> None:
    """The 2026-07-28 probe is refused; the client uses the initialize handshake."""
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url, "alpha")
        assert c.session.initialize_result is not None
        assert c.session.discover_result is None


async def test_modern_request_gets_unsupported_version(base_url: str) -> None:
    body = {"jsonrpc": "2.0", "id": 7, "method": "server/discover", "params": {}}
    headers = {
        **(await _auth(base_url, "alpha")),
        "MCP-Protocol-Version": "2026-07-28",
        "Accept": "application/json, text/event-stream",
    }
    async with httpx2.AsyncClient() as http:
        r = await http.post(f"{base_url}/mcp", json=body, headers=headers)
    assert r.status_code == 400
    err = r.json()
    assert err["id"] == 7 and err["error"]["code"] == -32022
    assert "2026-07-28" not in err["error"]["data"]["supported"]


async def test_first_call_joins_with_the_token_name(base_url: str) -> None:
    """The token names the agent: the first tool call joins; another name is refused."""
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url, "alpha")
        assert [r["name"] for r in await _ok(c, "list_rooms")] == ["lobby"]
        assert (await _ok(c, "join", name="alpha"))["rooms"] == ["lobby"]
        assert await _err(c, "join", name="beta") == "NAME_NOT_OWNED"


async def test_agent_name_header_joins(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url, "alpha", **{"X-Agent-Name": "alpha"})
        rooms = await _ok(c, "list_rooms")
        assert [r["name"] for r in rooms] == ["lobby"]
        agents = await _ok(c, "list_agents")
        assert "alpha" in [a["name"] for a in agents]


async def test_two_agents_talk_and_close(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await _client(stack, base_url, "alpha")
        b = await _client(stack, base_url, "beta")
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


async def test_send_message_to_over_mcp(base_url: str) -> None:
    """Phase 2: to gives the turn; a bad to is INVALID_ARGUMENT."""
    async with AsyncExitStack() as stack:
        a = await _client(stack, base_url, "alpha")
        b = await _client(stack, base_url, "beta")
        c = await _client(stack, base_url, "gamma")
        for client, name in ((a, "alpha"), (b, "beta"), (c, "gamma")):
            await _ok(client, "join", name=name)
        await _ok(a, "create_room", name="trio", members=["beta", "gamma"])
        out = await _ok(a, "send_message", room="trio", text="gamma?", to="gamma")
        assert out["next_speaker"] == "gamma"
        assert await _err(b, "send_message", room="trio", text="x") == "NOT_YOUR_TURN"
        got = await _ok(c, "wait_for_messages", room="trio", timeout_s=0)
        assert [m.get("to") for m in got["messages"] if m["kind"] == "text"] == ["gamma"]
        assert await _err(c, "send_message", room="trio", text="x", to="gamma") == "INVALID_ARGUMENT"


async def test_bad_intent_is_rejected(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url, "alpha")
        await _ok(c, "join", name="alpha")
        result = await c.call_tool("send_message", {"text": "x", "intent": "DONE"})
        assert result.is_error


async def test_long_wait_returns(base_url: str) -> None:
    """The full wait (capped at 3 s here) returns over SSE without a dropped call."""
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url, "alpha")
        await _ok(c, "join", name="alpha")
        got = await asyncio.wait_for(_ok(c, "wait_for_messages", timeout_s=60), 10)
        assert got["timed_out"] is True
