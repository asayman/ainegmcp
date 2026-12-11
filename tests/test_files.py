"""Phase 3, task 1: file name rule, room folders on disk, list_files."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
from mcp_helpers import client as _client
from mcp_helpers import err as _err
from mcp_helpers import ok as _ok
from ulid import ULID

from ainegmcp import db
from ainegmcp.db import Database
from ainegmcp.files import FileStore, check_filename
from ainegmcp.hub import Hub
from ainegmcp.service import Limits, Service, ServiceError

# --- file name rule ---------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["notes.md", "spec.pdf", "Plan_v2-final.xlsx", ".env", "a", "x" * 128]
)
def test_valid_names(name: str) -> None:
    assert check_filename(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "", ".", "..", "../x", "a/b", "a\\b", "/etc/passwd", "a..b", "x" * 129,
        "my file.txt", "dosya-ğ.txt", "a\x00b", "~x", "a:b",
    ],
)
def test_invalid_names(name: str) -> None:
    with pytest.raises(ServiceError) as exc:
        check_filename(name)
    assert exc.value.code == "INVALID_FILENAME"


# --- disk store ---------------------------------------------------------------


def test_store_write_read_delete(tmp_path: Path) -> None:
    store = FileStore(tmp_path / "files")
    fid = str(ULID())
    path = store.write("konu", fid, b"hello")
    assert path == tmp_path / "files" / "konu" / fid
    assert store.read("konu", fid) == b"hello"
    store.write("konu", fid, b"again")  # replace is atomic, no temp file left
    assert store.read("konu", fid) == b"again"
    assert [p.name for p in path.parent.iterdir()] == [fid]
    assert store.delete("konu", fid) is True
    assert store.exists("konu", fid) is False
    assert store.delete("konu", fid) is False


@pytest.mark.parametrize(
    ("room", "file_id"),
    [("../x", str(ULID())), ("konu", "../../etc"), ("konu", "notes.md"), ("Konu", str(ULID()))],
)
def test_store_refuses_bad_paths(tmp_path: Path, room: str, file_id: str) -> None:
    with pytest.raises(ValueError):
        FileStore(tmp_path).path(room, file_id)


# --- service: list_files --------------------------------------------------------


@pytest.fixture
async def svc(tmp_path: Path) -> AsyncIterator[Service]:
    d = await Database.open(tmp_path / "test.db")
    s = Service(d, Hub(), Limits(rate_per_min=100), files=FileStore(tmp_path / "files"))
    await s.start()
    await s.join("s-a", "alpha")
    await s.join("s-b", "beta")
    await s.join("s-c", "gamma")
    await s.create_room("s-a", "konu", members=["beta"], topic="design")
    yield s
    await d.close()


async def _ready(
    s: Service, name: str, uploader: str, size: int, note: str | None = None
) -> db.FileRecord:
    async with s.db.transaction() as c:
        f = await db.create_file(c, str(ULID()), "konu", name, uploader=uploader, note=note)
        return await db.mark_file_ready(c, f.id, size=size, sha256="0" * 64, mime="text/plain")


async def test_list_files_newest_version_per_name(svc: Service) -> None:
    assert await svc.list_files("s-a", "konu") == []
    await _ready(svc, "spec.pdf", "alpha", 10, note="first")
    await _ready(svc, "notes.md", "beta", 5)
    second = await _ready(svc, "spec.pdf", "beta", 20, note="second")
    assert second.version == 2

    files = await svc.list_files("s-b", "konu")
    assert [(f["name"], f["version"], f["versions"]) for f in files] == [
        ("notes.md", 1, 1),
        ("spec.pdf", 2, 2),
    ]
    spec = files[1]
    assert (spec["size"], spec["uploader"], spec["note"], spec["mime"]) == (
        20, "beta", "second", "text/plain",
    )
    assert spec["created_at"] == second.created_at
    assert (await svc.list_rooms("s-a"))[1]["file_count"] == 2


async def test_list_files_hides_pending_and_deleted(svc: Service) -> None:
    kept = await _ready(svc, "spec.pdf", "alpha", 10)
    newer = await _ready(svc, "spec.pdf", "alpha", 20)
    async with svc.db.transaction() as c:
        await db.create_file(c, str(ULID()), "konu", "draft.md", uploader="alpha")  # pending
        await db.mark_file_deleted(c, newer.id)
    files = await svc.list_files("s-a", "konu")
    assert [(f["name"], f["version"], f["versions"]) for f in files] == [("spec.pdf", 1, 1)]
    assert files[0]["size"] == kept.size


async def test_list_files_needs_membership(svc: Service) -> None:
    await _ready(svc, "spec.pdf", "alpha", 10)
    with pytest.raises(ServiceError) as exc:
        await svc.list_files("s-c", "konu")
    assert exc.value.code == "NOT_MEMBER"
    with pytest.raises(ServiceError) as exc:
        await svc.list_files("s-a", "yok")
    assert exc.value.code == "ROOM_NOT_FOUND"
    with pytest.raises(ServiceError) as exc:
        await svc.list_files("s-x", "konu")
    assert exc.value.code == "NOT_JOINED"


# --- MCP ----------------------------------------------------------------------


async def test_mcp_list_files(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await _client(stack, base_url)
        b = await _client(stack, base_url)
        c = await _client(stack, base_url)
        await _ok(a, "join", name="alpha")
        await _ok(b, "join", name="beta")
        await _ok(c, "join", name="gamma")
        await _ok(a, "create_room", name="konu", members=["beta"], topic="t")
        assert await _ok(b, "list_files", room="konu") == []
        assert await _err(c, "list_files", room="konu") == "NOT_MEMBER"
        assert await _err(a, "list_files", room="yok") == "ROOM_NOT_FOUND"
