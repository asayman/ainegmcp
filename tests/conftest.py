"""Shared fixtures: the app on real HTTP (uvicorn on a free local port)."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from ainegmcp import accounts, db
from ainegmcp.app import create_app
from ainegmcp.config import load_settings
from ainegmcp.db import Database

ADMIN_TOKEN = "a" * 64  # /transcript and /metrics only (ADR-013)
TEST_PASSWORD_HASH = "scrypt$16384$8$1$00$00"  # never matches; tests do not sign in with it
ADMIN_USER = "boss"  # the admin account of `admin_url` (ADR-013)
ADMIN_PASSWORD = "boss password 123"
_ADMIN_HASH: list[str] = []  # scrypt once per test run

# Base URL of each running test server -> its app.
APPS: dict[str, Any] = {}


def server_db(base_url: str) -> Database:
    """The running test server's database (same connection and lock as the app)."""
    return APPS[base_url].state.runtime.get_service().db


async def agent_token(base_url: str, name: str, *, owner: str = "tester") -> str:
    """Give `name` to user `owner` in the test server's database and return its token.

    The token is `aineg_test_<name>`, the same on every call.
    """
    token = f"{accounts.AGENT_TOKEN_PREFIX}test_{name}"
    h = accounts.token_hash(token)
    async with server_db(base_url).transaction() as c:
        user = await db.get_user_by_name(c, owner)
        if user is None:
            user = await db.create_user(c, owner, TEST_PASSWORD_HASH)
        if await db.claim_agent(c, name, user.id) is None:
            await c.execute("UPDATE agents SET owner_id = ? WHERE name = ?", (user.id, name))
        live = await db.live_agent_token(c, name)
        if live is None or live.token_hash != h:
            await db.issue_agent_token(c, h, name)
    return token


async def create_admin(
    base_url: str, username: str = ADMIN_USER, password: str = ADMIN_PASSWORD
) -> int:
    """Create the admin account in the test server's database; returns its id."""
    if password == ADMIN_PASSWORD:
        if not _ADMIN_HASH:
            _ADMIN_HASH.append(accounts.hash_password(ADMIN_PASSWORD))
        password_hash = _ADMIN_HASH[0]
    else:
        password_hash = accounts.hash_password(password)
    async with server_db(base_url).transaction() as c:
        user = await db.create_user(c, username, password_hash, is_admin=True)
    return user.id


@contextlib.asynccontextmanager
async def serve(
    tmp_path: Path, apps: list[Any] | None = None, **overrides: Any
) -> AsyncIterator[str]:
    """Run the app; `apps`, if given, receives the app object (for its state)."""
    settings = load_settings(
        _env_file=None,  # a developer's local .env must not leak into tests
        public_url="http://localhost:8000",
        db_path=tmp_path / "test.db",
        files_dir=tmp_path / "files",
        wait_max_s=3,
        **overrides,
    )
    app = create_app(settings)
    if apps is not None:
        apps.append(app)
    config = uvicorn.Config(
        app, host="127.0.0.1", port=0, log_level="warning", lifespan="on"
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    for _ in range(500):
        if server.started:
            break
        await asyncio.sleep(0.01)
    assert server.started
    port = server.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    APPS[url] = app
    try:
        yield url
    finally:
        APPS.pop(url, None)
        server.should_exit = True
        await asyncio.wait_for(task, 10)


@pytest.fixture
async def base_url(tmp_path: Path) -> AsyncIterator[str]:
    """Server without an admin token or admin account: /transcript is closed."""
    async with serve(tmp_path) as url:
        yield url


@pytest.fixture
async def admin_url(tmp_path: Path) -> AsyncIterator[str]:
    """Server with an admin token (/transcript, /metrics) and the admin account
    `ADMIN_USER` / `ADMIN_PASSWORD` (/watch, ADR-013)."""
    async with serve(tmp_path, admin_token=ADMIN_TOKEN) as url:
        await create_admin(url)
        yield url
