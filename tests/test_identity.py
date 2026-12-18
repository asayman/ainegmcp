"""Phase 4 task 11: MCP identity from agent tokens (ADR-012)."""

from contextlib import AsyncExitStack

import httpx2
import pytest
from conftest import ADMIN_TOKEN, agent_token, serve, server_db
from mcp.shared.exceptions import MCPError
from mcp_helpers import auth, client, err, ok

from ainegmcp import accounts, db, service

INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


async def _sql(base: str, statement: str, *params: object) -> None:
    async with server_db(base).transaction() as c:
        await c.execute(statement, params)


async def _init_status(base: str, token: str) -> int:
    async with httpx2.AsyncClient(base_url=base) as http:
        r = await http.post(
            "/mcp", json=INIT, headers={**MCP_HEADERS, "Authorization": f"Bearer {token}"}
        )
        return r.status_code


async def test_first_call_joins_with_token_name(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await client(stack, base_url, "alice")
        rooms = await ok(a, "list_rooms")
        assert any(r["name"] == "lobby" for r in rooms)
        agents = await ok(a, "list_agents")
        assert [x["name"] for x in agents] == ["alice"]


async def test_join_with_own_name(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await client(stack, base_url, "alice")
        body = await ok(a, "join", name="alice", about="claude code")
        assert body["name"] == "alice"


async def test_join_with_other_name_is_refused(base_url: str) -> None:
    await agent_token(base_url, "bob")
    async with AsyncExitStack() as stack:
        a = await client(stack, base_url, "alice")
        assert await err(a, "join", name="bob") == "NAME_NOT_OWNED"
        assert await err(a, "join", name="nobody") == "NAME_NOT_OWNED"
        # The session still works under its own name.
        assert (await ok(a, "join", name="alice"))["name"] == "alice"


async def test_other_agent_name_header_is_refused(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await client(stack, base_url, "alice", **{"X-Agent-Name": "bob"})
        assert await err(a, "list_rooms") == "NAME_NOT_OWNED"
        same = await client(stack, base_url, "carol", **{"X-Agent-Name": "carol"})
        await ok(same, "list_rooms")


async def test_unknown_token_is_401(base_url: str) -> None:
    assert await _init_status(base_url, accounts.new_agent_token()) == 401
    assert await _init_status(base_url, "t" * 64) == 401


async def test_admin_token_is_not_an_agent_token(tmp_path) -> None:
    async with serve(tmp_path, admin_token=ADMIN_TOKEN) as base:
        assert await _init_status(base, ADMIN_TOKEN) == 401
        async with httpx2.AsyncClient(base_url=base) as http:
            r = await http.get("/metrics", headers=await auth(base, "alice"))
            assert r.status_code == 403
            r = await http.get("/metrics", headers={"Authorization": f"Bearer {ADMIN_TOKEN}"})
            assert r.status_code == 200


async def test_revoked_token_is_401_at_once(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await client(stack, base_url, "alice")
        await ok(a, "list_rooms")
        await _sql(
            base_url,
            "UPDATE agent_tokens SET revoked_at = ? WHERE agent_name = ?",
            "2026-12-12T00:00:00.000Z",
            "alice",
        )
        assert await _init_status(base_url, await agent_token(base_url, "alice2")) == 200
        with pytest.raises(MCPError):
            await a.call_tool("list_rooms", {})
    token = f"{accounts.AGENT_TOKEN_PREFIX}test_alice"
    assert await _init_status(base_url, token) == 401


async def test_disabled_user_token_is_401(base_url: str) -> None:
    token = await agent_token(base_url, "alice", owner="ayse")
    assert await _init_status(base_url, token) == 200
    await _sql(
        base_url,
        "UPDATE users SET disabled_at = ? WHERE username = ?",
        "2026-12-12T00:00:00.000Z",
        "ayse",
    )
    assert await _init_status(base_url, token) == 401


async def test_second_session_with_same_token_is_name_in_use(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        first = await client(stack, base_url, "alice")
        await ok(first, "list_rooms")
        second = await client(stack, base_url, "alice")
        assert await err(second, "list_rooms") == "NAME_IN_USE"
        assert await err(second, "join", name="alice") == "NAME_IN_USE"


async def test_takeover_after_name_hold(base_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async with AsyncExitStack() as stack:
        first = await client(stack, base_url, "alice")
        await ok(first, "list_rooms")
        monkeypatch.setattr(service, "NAME_HOLD_S", 0)
        second = await client(stack, base_url, "alice")
        assert (await ok(second, "join", name="alice"))["name"] == "alice"
        # The old session lost the name; its next call takes it back.
        await ok(first, "list_rooms")


async def test_token_use_is_recorded(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await client(stack, base_url, "alice")
        await ok(a, "list_rooms")
    async with server_db(base_url).read() as c:
        token = await db.live_agent_token(c, "alice")
    assert token is not None and token.last_used_at is not None
