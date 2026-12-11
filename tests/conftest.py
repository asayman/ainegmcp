"""Shared fixtures: the app on real HTTP (uvicorn on a free local port)."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from ainegmcp.app import create_app
from ainegmcp.config import load_settings

TOKEN = "t" * 64
ADMIN_TOKEN = "a" * 64


@contextlib.asynccontextmanager
async def serve(
    tmp_path: Path, apps: list[Any] | None = None, **overrides: Any
) -> AsyncIterator[str]:
    """Run the app; `apps`, if given, receives the app object (for its state)."""
    settings = load_settings(
        _env_file=None,  # a developer's local .env must not leak into tests
        access_token=TOKEN,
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
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 10)


@pytest.fixture
async def base_url(tmp_path: Path) -> AsyncIterator[str]:
    """Server without an admin token: /transcript is closed."""
    async with serve(tmp_path) as url:
        yield url


@pytest.fixture
async def admin_url(tmp_path: Path) -> AsyncIterator[str]:
    """Server with an admin token: /transcript is open to it."""
    async with serve(tmp_path, admin_token=ADMIN_TOKEN) as url:
        yield url
