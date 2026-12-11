"""Auth middleware (Phase 1, task 8): Bearer token on everything but /healthz.

Covers test scenario T-01 (no token: 401).
"""

from collections.abc import AsyncIterator

import httpx2
import pytest
from conftest import agent_token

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


@pytest.fixture
async def http(base_url: str) -> AsyncIterator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient(base_url=base_url) as client:
        yield client


async def _post_init(http: httpx2.AsyncClient, **headers: str) -> httpx2.Response:
    return await http.post("/mcp", json=INIT, headers={**MCP_HEADERS, **headers})


async def test_healthz_needs_no_token(http: httpx2.AsyncClient) -> None:
    r = await http.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_no_token_is_401(http: httpx2.AsyncClient) -> None:
    r = await _post_init(http)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert r.json()["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    "value",
    [
        f"Bearer {'x' * 64}",
        "Bearer {T_SHORT}",
        "Bearer {T}extra",
        "Basic {T}",
        "{T}",
        "Bearer",
        "",
    ],
)
async def test_bad_token_is_401(http: httpx2.AsyncClient, base_url: str, value: str) -> None:
    token = await agent_token(base_url, "alice")
    value = value.replace("{T_SHORT}", token[:-1]).replace("{T}", token)
    r = await _post_init(http, Authorization=value)
    assert r.status_code == 401


async def test_401_before_protocol_version_check(http: httpx2.AsyncClient) -> None:
    """Without a token the -32022 answer (and its version list) is not shown."""
    r = await _post_init(http, **{"MCP-Protocol-Version": "2026-07-28"})
    assert r.status_code == 401


@pytest.mark.parametrize("method", ["GET", "DELETE"])
async def test_other_mcp_methods_need_token(http: httpx2.AsyncClient, method: str) -> None:
    r = await http.request(method, "/mcp", headers=MCP_HEADERS)
    assert r.status_code == 401


async def test_unknown_path_needs_token(http: httpx2.AsyncClient) -> None:
    assert (await http.get("/nope")).status_code == 401


@pytest.mark.parametrize("scheme", ["Bearer", "bearer", "BEARER"])
async def test_valid_token_passes(
    http: httpx2.AsyncClient, base_url: str, scheme: str
) -> None:
    token = await agent_token(base_url, "alice")
    r = await _post_init(http, Authorization=f"{scheme} {token}")
    assert r.status_code == 200
    assert r.headers.get("mcp-session-id")
