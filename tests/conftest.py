"""Shared fixtures: the app on real HTTP (uvicorn on a free local port)."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import uvicorn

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
