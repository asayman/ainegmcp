"""MCP client helpers for the HTTP tests. Tokens come from conftest.agent_token."""

import json
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from conftest import agent_token


async def auth(base: str, agent: str) -> dict[str, str]:
    """Authorization header with the agent token of `agent` (created if missing)."""
    return {"Authorization": f"Bearer {await agent_token(base, agent)}"}


async def client(stack: AsyncExitStack, base: str, agent: str, **headers: str) -> Client:
    """MCP client whose bearer token belongs to `agent`."""
    headers = {**(await auth(base, agent)), **headers}
    http = await stack.enter_async_context(httpx2.AsyncClient(headers=headers, timeout=30))
    transport = streamable_http_client(f"{base}/mcp", http_client=http)
    return await stack.enter_async_context(Client(transport, mode="auto"))


async def call(c: Client, tool: str, **args: Any) -> tuple[bool, Any]:
    result = await c.call_tool(tool, args)
    text = result.content[0].text  # type: ignore[union-attr]
    return bool(result.is_error), json.loads(text)


async def ok(c: Client, tool: str, **args: Any) -> Any:
    is_error, body = await call(c, tool, **args)
    assert not is_error, body
    return body


async def err(c: Client, tool: str, **args: Any) -> str:
    is_error, body = await call(c, tool, **args)
    assert is_error, body
    return str(body["code"])
