"""Disk warning and /healthz checks (Phase 4, task 6)."""

import asyncio
import contextlib
import logging
import os
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import serve

from ainegmcp.db import Database
from ainegmcp.files import FileStore
from ainegmcp.hub import Hub
from ainegmcp.service import Limits, Service


@pytest.fixture
async def disk(tmp_path: Path) -> AsyncIterator[tuple[Service, list[int]]]:
    used = [0]  # percent of a 1000-byte disk
    d = await Database.open(tmp_path / "test.db")
    s = Service(
        d, Hub(), Limits(rate_per_min=100, disk_max_used=0.8),
        files=FileStore(tmp_path / "files"),
        disk_usage=lambda _p: (1000, used[0] * 10),
    )
    await s.start()
    try:
        yield s, used
    finally:
        await d.close()


def _warnings(caplog: pytest.LogCaptureFixture) -> int:
    return sum(1 for r in caplog.records if r.levelno == logging.WARNING and "disk" in r.message)


async def test_disk_warning_once_per_crossing(
    disk: tuple[Service, list[int]], caplog: pytest.LogCaptureFixture
) -> None:
    s, used = disk
    caplog.set_level(logging.WARNING, logger="ainegmcp")
    for percent, high, count in [
        (50, False, 0),
        (69, False, 0),
        (70, True, 1),  # limit 80 - 10 points
        (78, True, 1),  # still high: no second line
        (95, True, 1),
        (60, False, 1),  # back below: the next crossing warns again
        (72, True, 2),
    ]:
        used[0] = percent
        assert await s.check_disk() is high, percent
        assert _warnings(caplog) == count, percent
    assert "72.0% used: uploads stop at 80%" in caplog.text


async def test_sweeper_checks_the_disk(
    disk: tuple[Service, list[int]], caplog: pytest.LogCaptureFixture
) -> None:
    s, used = disk
    used[0] = 75
    caplog.set_level(logging.WARNING, logger="ainegmcp")
    task = asyncio.create_task(s.run_sweeper(interval_s=0.01))
    try:
        for _ in range(100):
            if _warnings(caplog):
                break
            await asyncio.sleep(0.01)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    assert _warnings(caplog) == 1


@pytest.fixture
async def live(tmp_path: Path) -> AsyncIterator[tuple[str, Any]]:
    apps: list[Any] = []
    async with serve(tmp_path, apps=apps) as url:
        yield url, apps[0]


async def _health(url: str) -> httpx2.Response:
    async with httpx2.AsyncClient() as http:
        return await http.get(f"{url}/healthz")


async def test_healthz_ok(live: tuple[str, Any]) -> None:
    url, _ = live
    r = await _health(url)
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert r.headers["cache-control"] == "no-store"


class _BrokenDb:
    @contextlib.asynccontextmanager
    async def read(self) -> AsyncIterator[Any]:
        raise RuntimeError("database is gone")
        yield


async def test_healthz_503_when_db_fails(
    live: tuple[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, app = live
    service = app.state.runtime.get_service()
    monkeypatch.setattr(service, "db", _BrokenDb())
    r = await _health(url)
    monkeypatch.undo()  # shutdown closes the real database
    assert r.status_code == 503
    assert r.json() == {"status": "error", "failed": ["db"]}
    assert "gone" not in r.text


async def test_healthz_503_when_db_hangs(
    live: tuple[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from ainegmcp import service as service_module

    monkeypatch.setattr(service_module, "HEALTH_DB_TIMEOUT_S", 0.2)
    url, app = live
    service = app.state.runtime.get_service()
    async with service.db.transaction():  # holds the lock, like a stuck write
        r = await asyncio.wait_for(_health(url), 5)
    assert r.status_code == 503 and r.json()["failed"] == ["db"]


async def test_healthz_503_when_file_folder_is_gone(live: tuple[str, Any]) -> None:
    url, app = live
    root = app.state.runtime.get_service().files.root
    assert root.is_dir()  # created at start
    shutil.rmtree(root)
    r = await _health(url)
    assert r.status_code == 503 and r.json() == {"status": "error", "failed": ["files"]}
    assert str(root) not in r.text
    root.mkdir()
    assert (await _health(url)).status_code == 200


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write to a read-only folder")
async def test_healthz_503_when_file_folder_is_read_only(live: tuple[str, Any]) -> None:
    url, app = live
    root = app.state.runtime.get_service().files.root
    root.chmod(0o500)
    try:
        r = await _health(url)
    finally:
        root.chmod(0o700)
    assert r.status_code == 503 and r.json()["failed"] == ["files"]
