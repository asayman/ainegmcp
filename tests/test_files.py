"""Phase 3, task 1: file name rule, room folders on disk, list_files."""

import asyncio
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


# --- task 2: upload_text_file and the file message ----------------------------


async def _stamp_old(s: Service, name: str) -> None:
    async with s.db.transaction() as c:
        await c.execute(
            "UPDATE agents SET last_seen = '2000-01-01T00:00:00.000Z' WHERE name = ?", (name,)
        )


async def test_upload_text_file_posts_file_message(svc: Service, tmp_path: Path) -> None:
    out = await svc.upload_text_file("s-a", "konu", "notes.md", "# Notlar\n", note="taslak")
    assert (out["name"], out["version"], out["size"]) == ("notes.md", 1, 9)
    stored = tmp_path / "files" / "konu" / out["file_id"]
    assert stored.read_bytes() == b"# Notlar\n"

    got = await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    msg = got["messages"][-1]
    assert (msg["seq"], msg["kind"], msg["sender"], msg["text"]) == (
        out["seq"], "file", "alpha", "taslak",
    )
    assert msg["file"] == {"name": "notes.md", "version": 1, "size": 9}
    assert "intent" not in msg

    second = await svc.upload_text_file("s-b", "konu", "notes.md", "# Notlar v2\n")
    assert second["version"] == 2 and second["seq"] == out["seq"] + 1
    files = await svc.list_files("s-a", "konu")
    assert [(f["name"], f["version"], f["versions"], f["uploader"]) for f in files] == [
        ("notes.md", 2, 2, "beta")
    ]
    assert files[0]["mime"].startswith("text/")
    history = await svc.read_history("s-a", "konu")
    assert [m["file"]["version"] for m in history["messages"] if m["kind"] == "file"] == [1, 2]


async def test_upload_text_file_limits(svc: Service, tmp_path: Path) -> None:
    limit = 256 * 1024
    assert (await svc.upload_text_file("s-a", "konu", "big.txt", "x" * limit))["size"] == limit
    with pytest.raises(ServiceError) as exc:
        await svc.upload_text_file("s-a", "konu", "big.txt", "x" * (limit + 1))
    assert exc.value.code == "TOO_LARGE" and exc.value.extra["limit"] == limit
    with pytest.raises(ServiceError) as exc:
        await svc.upload_text_file("s-a", "konu", "u.txt", "ç" * (limit // 2 + 1))  # 2 B/char
    assert exc.value.code == "TOO_LARGE"
    for bad in ("../x", "a/b.md", ""):
        with pytest.raises(ServiceError) as exc:
            await svc.upload_text_file("s-a", "konu", bad, "x")
        assert exc.value.code == "INVALID_FILENAME"
    with pytest.raises(ServiceError) as exc:
        await svc.upload_text_file("s-a", "konu", "n.md", "x", note="n" * 281)
    assert exc.value.code == "INVALID_ARGUMENT"
    with pytest.raises(ServiceError) as exc:
        await svc.upload_text_file("s-a", "konu", "n.md", "x", reply_to=999)
    assert exc.value.code == "INVALID_ARGUMENT"
    with pytest.raises(ServiceError) as exc:
        await svc.upload_text_file("s-c", "konu", "n.md", "x")
    assert exc.value.code == "NOT_MEMBER"
    # Nothing of the refused uploads reached the folder or the disk.
    assert [f["name"] for f in await svc.list_files("s-a", "konu")] == ["big.txt"]
    assert len(list((tmp_path / "files" / "konu").iterdir())) == 1


async def test_upload_does_not_use_the_turn(svc: Service) -> None:
    """Decision 2026-12-11: anyone uploads at any time; the turn holder stays."""
    before = (await svc.list_rooms("s-b"))[1]
    assert before["your_turn"] is False and before["turns"] == 0
    await svc.upload_text_file("s-b", "konu", "plan.md", "plan")  # not beta's turn
    after = (await svc.list_rooms("s-b"))[1]
    assert (after["your_turn"], after["turns"], after["file_count"]) == (False, 0, 1)
    assert (await svc.list_rooms("s-a"))[1]["your_turn"] is True
    sent = await svc.send_message("s-a", room="konu", text="read plan.md")
    assert sent["next_speaker"] == "beta" and sent["turns"] == 1


async def test_upload_wakes_a_waiting_agent(svc: Service) -> None:
    await svc.wait_for_messages("s-b", room="konu", timeout_s=0)  # drain the invite
    waiter = asyncio.create_task(svc.wait_for_messages("s-b", room="konu", timeout_s=5))
    await asyncio.sleep(0.2)
    await svc.upload_text_file("s-a", "konu", "notes.md", "hi")
    got = await asyncio.wait_for(waiter, 5)
    assert got["timed_out"] is False
    assert [m["kind"] for m in got["messages"]] == ["file"]


async def test_upload_into_closed_room(svc: Service) -> None:
    await svc.close_room("s-a", "konu")
    with pytest.raises(ServiceError) as exc:
        await svc.upload_text_file("s-a", "konu", "n.md", "x")
    assert exc.value.code == "ROOM_CLOSED"


async def test_failed_upload_leaves_no_bytes(
    svc: Service, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "append_message", boom)
    with pytest.raises(RuntimeError):
        await svc.upload_text_file("s-a", "konu", "n.md", "x")
    monkeypatch.undo()
    assert await svc.list_files("s-a", "konu") == []
    folder = tmp_path / "files" / "konu"
    assert not folder.exists() or list(folder.iterdir()) == []
    async with svc.db.read() as c:
        rows = await c.execute_fetchall("SELECT count(*) FROM files")
    assert list(rows)[0][0] == 0


async def test_rejoin_rewind_skips_own_file_messages(svc: Service) -> None:
    """Issue #15 with files: beta uploads while it owes an answer, then drops."""
    await svc.send_message("s-a", room="konu", text="question 1")
    await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    await svc.upload_text_file("s-b", "konu", "draft.md", "half an answer")
    await _stamp_old(svc, "beta")
    out = await svc.join("s-b2", "beta")
    assert out["unread"]["konu"] == 2  # invite notice and question; own file is skipped
    again = await svc.wait_for_messages("s-b2", room="konu", timeout_s=0)
    assert [m["text"] for m in again["messages"] if m["kind"] == "text"] == ["question 1"]


async def test_deleted_file_shows_in_old_messages(svc: Service) -> None:
    out = await svc.upload_text_file("s-a", "konu", "notes.md", "hi")
    async with svc.db.transaction() as c:
        await db.mark_file_deleted(c, out["file_id"])
    history = await svc.read_history("s-b", "konu")
    assert history["messages"][-1]["file"] == {
        "name": "notes.md", "version": 1, "size": 2, "deleted": True,
    }


async def test_mcp_upload_text_file(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await _client(stack, base_url)
        b = await _client(stack, base_url)
        await _ok(a, "join", name="alpha")
        await _ok(b, "join", name="beta")
        await _ok(a, "create_room", name="konu", members=["beta"], topic="t")
        await _ok(b, "wait_for_messages", room="konu", timeout_s=0)
        out = await _ok(b, "upload_text_file", room="konu", name="notes.md", content="hi")
        assert (out["name"], out["version"]) == ("notes.md", 1)
        got = await _ok(a, "wait_for_messages", room="konu", timeout_s=0)
        assert got["messages"][-1]["file"] == {"name": "notes.md", "version": 1, "size": 2}
        assert await _err(b, "upload_text_file", room="konu", name="../x", content="x") == (
            "INVALID_FILENAME"
        )
