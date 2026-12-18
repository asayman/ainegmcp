"""Phase 3, task 1: file name rule, room folders on disk, list_files."""

import asyncio
import contextlib
import hashlib
import math
import struct
import threading
import zlib
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import serve
from mcp_helpers import client as _client
from mcp_helpers import err as _err
from mcp_helpers import ok as _ok
from ulid import ULID

from ainegmcp import db
from ainegmcp import service as service_module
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
        a = await _client(stack, base_url, "alpha")
        b = await _client(stack, base_url, "beta")
        c = await _client(stack, base_url, "gamma")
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
        a = await _client(stack, base_url, "alpha")
        b = await _client(stack, base_url, "beta")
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


# --- task 3: request_upload and PUT /files/up/<ticket> --------------------------


def make_pdf(*pages: str) -> bytes:
    """A minimal PDF with one line of Helvetica text per page."""
    objs: list[bytes] = []
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    font = 3 + 2 * len(pages)
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1, xref,
    )
    return bytes(out)


async def _body(*chunks: bytes) -> AsyncIterator[bytes]:
    for chunk in chunks:
        yield chunk


def _token(out: dict[str, object]) -> str:
    return str(out["upload_url"]).rsplit("/", 1)[1]


@pytest.fixture
async def small(tmp_path: Path) -> AsyncIterator[Service]:
    """Like `svc`, with a 1000-byte file limit and a public URL."""
    d = await Database.open(tmp_path / "test.db")
    s = Service(
        d, Hub(), Limits(rate_per_min=100, max_file_bytes=1000),
        files=FileStore(tmp_path / "files"), public_url="https://mcp.example.test/",
    )
    await s.start()
    await s.join("s-a", "alpha")
    await s.join("s-b", "beta")
    await s.join("s-c", "gamma")
    await s.create_room("s-a", "konu", members=["beta"], topic="design")
    yield s
    await d.close()


async def test_request_upload_gives_a_link(small: Service) -> None:
    out = await small.request_upload("s-b", "konu", "spec.bin", 10, note="spec")
    assert str(out["upload_url"]).startswith("https://mcp.example.test/files/up/")
    assert len(_token(out)) >= 40
    assert out["command"] == f"curl -sS --fail-with-body -T <local_path> {out['upload_url']}"
    assert (out["name"], out["version"]) == ("spec.bin", 1)
    assert str(out["expires_at"]).endswith("Z")
    assert await small.list_files("s-a", "konu") == []  # pending files are not listed
    async with small.db.read() as c:
        rows = list(await c.execute_fetchall("SELECT token_hash FROM transfer_tickets"))
    assert rows[0][0] != _token(out)  # only the hash is stored


async def test_request_upload_checks(small: Service) -> None:
    assert (await small.request_upload("s-a", "konu", "max.bin", 1000))["version"] == 1
    cases = [
        (("s-a", "konu", "big.bin", 1001), {}, "TOO_LARGE"),
        (("s-a", "konu", "neg.bin", -1), {}, "INVALID_ARGUMENT"),
        (("s-a", "konu", "../x", 1), {}, "INVALID_FILENAME"),
        (("s-c", "konu", "x.bin", 1), {}, "NOT_MEMBER"),
        (("s-a", "konu", "x.bin", 1), {"reply_to": 99}, "INVALID_ARGUMENT"),
        (("s-a", "konu", "x.bin", 1), {"note": "n" * 281}, "INVALID_ARGUMENT"),
    ]
    for args, kwargs, code in cases:
        with pytest.raises(ServiceError) as exc:
            await small.request_upload(*args, **kwargs)
        assert exc.value.code == code, args
    await small.close_room("s-a", "konu")
    with pytest.raises(ServiceError) as exc:
        await small.request_upload("s-a", "konu", "x.bin", 1)
    assert exc.value.code == "ROOM_CLOSED"


async def test_upload_body_posts_file_message(small: Service, tmp_path: Path) -> None:
    await small.send_message("s-a", room="konu", text="send the data please")  # seq 2
    await small.wait_for_messages("s-b", room="konu", timeout_s=0)
    data = b"\x00\x01binary\xff" * 10
    req = await small.request_upload("s-b", "konu", "data.bin", len(data), reply_to=2)

    waiter = asyncio.create_task(small.wait_for_messages("s-a", room="konu", timeout_s=5))
    await asyncio.sleep(0.2)
    out = await small.receive_upload(_token(req), _body(data[:7], data[7:]), len(data))
    assert (out["name"], out["version"], out["size"]) == ("data.bin", 1, len(data))
    assert out["sha256"] == hashlib.sha256(data).hexdigest()
    assert out["pdf_text"] is False
    assert (tmp_path / "files" / "konu" / str(out["file_id"])).read_bytes() == data

    got = await asyncio.wait_for(waiter, 5)
    msg = got["messages"][-1]
    assert (msg["kind"], msg["sender"], msg["reply_to"]) == ("file", "beta", 2)
    assert msg["file"] == {"name": "data.bin", "version": 1, "size": len(data)}
    # The turn did not move: beta still owes the answer.
    assert (await small.list_rooms("s-b"))[1]["your_turn"] is True
    files = await small.list_files("s-a", "konu")
    assert files[0]["mime"] == "application/octet-stream"
    # Leftover temp files would show up here.
    assert [p.name for p in (tmp_path / "files" / "konu").iterdir()] == [out["file_id"]]


async def test_ticket_is_single_use_and_expires(small: Service) -> None:
    req = await small.request_upload("s-a", "konu", "a.txt", 2)
    await small.receive_upload(_token(req), _body(b"hi"), 2)
    with pytest.raises(ServiceError) as exc:
        await small.receive_upload(_token(req), _body(b"hi"), 2)
    assert exc.value.code == "TICKET_INVALID"
    with pytest.raises(ServiceError) as exc:
        await small.receive_upload("not-a-ticket", _body(b"hi"), 2)
    assert exc.value.code == "TICKET_INVALID"

    old = await small.request_upload("s-a", "konu", "b.txt", 2)
    async with small.db.transaction() as c:
        await c.execute("UPDATE transfer_tickets SET expires_at = '2000-01-01T00:00:00.000Z'")
    with pytest.raises(ServiceError) as exc:
        await small.receive_upload(_token(old), _body(b"hi"), 2)
    assert exc.value.code == "TICKET_INVALID"


@pytest.mark.parametrize(
    ("chunks", "length"),
    [
        ((b"hello", b"!"), None),  # body longer than declared, no Content-Length
        ((b"hel",), None),  # body shorter
        ((b"hello",), 6),  # Content-Length says something else
    ],
)
async def test_size_mismatch_frees_the_version(
    small: Service, tmp_path: Path, chunks: tuple[bytes, ...], length: int | None
) -> None:
    req = await small.request_upload("s-a", "konu", "n.txt", 5)
    with pytest.raises(ServiceError) as exc:
        await small.receive_upload(_token(req), _body(*chunks), length)
    assert exc.value.code == "SIZE_MISMATCH" and exc.value.extra["expected"] == 5
    async with small.db.read() as c:
        assert list(await c.execute_fetchall("SELECT count(*) FROM files"))[0][0] == 0
        assert list(await c.execute_fetchall("SELECT count(*) FROM transfer_tickets"))[0][0] == 0
    folder = tmp_path / "files" / "konu"
    assert not folder.exists() or list(folder.iterdir()) == []
    assert (await small.request_upload("s-a", "konu", "n.txt", 5))["version"] == 1


async def test_room_closed_before_body(small: Service) -> None:
    req = await small.request_upload("s-a", "konu", "late.txt", 2)
    await small.close_room("s-a", "konu")
    with pytest.raises(ServiceError) as exc:
        await small.receive_upload(_token(req), _body(b"hi"), 2)
    assert exc.value.code == "ROOM_CLOSED"
    async with small.db.read() as c:
        assert list(await c.execute_fetchall("SELECT count(*) FROM files"))[0][0] == 0


async def test_pdf_text_is_extracted(svc: Service, tmp_path: Path) -> None:
    pdf = make_pdf("Hello first page", "Second page here")
    req = await svc.request_upload("s-a", "konu", "spec.pdf", len(pdf))
    out = await svc.receive_upload(_token(req), _body(pdf), len(pdf))
    assert out["mime"] == "application/pdf" and out["pdf_text"] is True
    fid = str(out["file_id"])
    async with svc.db.read() as c:
        f = await db.get_file(c, fid)
    assert f is not None and f.text_cache == f"{fid}.txt"
    text = (tmp_path / "files" / "konu" / f.text_cache).read_text("utf-8")
    assert "--- page 1 ---\nHello first page" in text
    assert "--- page 2 ---\nSecond page here" in text
    assert svc.files is not None and svc.files.delete("konu", fid)
    assert list((tmp_path / "files" / "konu").iterdir()) == []


async def test_broken_pdf_is_kept_without_text(svc: Service) -> None:
    broken = b"%PDF-1.4\nthis is not really a pdf\n%%EOF\n"
    req = await svc.request_upload("s-a", "konu", "bad.pdf", len(broken))
    out = await svc.receive_upload(_token(req), _body(broken), len(broken))
    assert out["pdf_text"] is False
    assert [f["name"] for f in await svc.list_files("s-a", "konu")] == ["bad.pdf"]


async def test_http_upload_with_ticket_only(base_url: str) -> None:
    """T-12 path: request_upload over MCP, then a plain PUT without the access token."""
    pdf = make_pdf("Ticket upload works")
    async with AsyncExitStack() as stack:
        a = await _client(stack, base_url, "alpha")
        b = await _client(stack, base_url, "beta")
        await _ok(a, "join", name="alpha")
        await _ok(b, "join", name="beta")
        await _ok(a, "create_room", name="konu", members=["beta"], topic="t")
        await _ok(a, "wait_for_messages", room="konu", timeout_s=0)
        req = await _ok(b, "request_upload", room="konu", name="spec.pdf", size=len(pdf))
        url = req["upload_url"].replace("http://localhost:8000", base_url)
        async with httpx2.AsyncClient() as http:
            r = await http.put(url, content=pdf)
            assert r.status_code == 201, r.text
            assert r.json()["version"] == 1 and r.json()["pdf_text"] is True
            again = await http.put(url, content=pdf)
            assert again.status_code == 410 and again.json()["code"] == "TICKET_INVALID"

            req2 = await _ok(b, "request_upload", room="konu", name="x.txt", size=3)
            url2 = req2["upload_url"].replace("http://localhost:8000", base_url)
            bad = await http.put(url2, content=b"toolong")
            assert bad.status_code == 400 and bad.json()["code"] == "SIZE_MISMATCH"
            # Other paths still need the access token.
            assert (await http.get(f"{base_url}/mcp")).status_code == 401
        got = await _ok(a, "wait_for_messages", room="konu", timeout_s=0)
        assert got["messages"][-1]["file"] == {"name": "spec.pdf", "version": 1, "size": len(pdf)}
        assert await _err(b, "request_upload", room="konu", name="big.bin", size=21 * 2**20) == (
            "TOO_LARGE"
        )


# --- task 4: read_file, get_download_url and GET /files/down/<ticket> -----------


def make_png() -> bytes:
    """A real 1x1 PNG, so libmagic says image/png."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body)
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _down_token(out: dict[str, object]) -> str:
    return str(out["download_url"]).rsplit("/", 1)[1]


async def _upload(s: Service, name: str, data: bytes, session: str = "s-a") -> dict[str, object]:
    req = await s.request_upload(session, "konu", name, len(data))
    return await s.receive_upload(_token(req), _body(data), len(data))


async def test_read_file_pages_through_the_whole_text(small: Service) -> None:
    text = "çğ" * 50 + "end"  # non-ASCII: offsets count characters, not bytes
    await small.upload_text_file("s-a", "konu", "notes.md", text)
    parts: list[str] = []
    offset: int | None = 0
    while offset is not None:
        out = await small.read_file("s-b", "konu", "notes.md", offset=offset, length=30)
        assert (out["name"], out["version"], out["total"]) == ("notes.md", 1, len(text))
        assert out["offset"] == offset and len(out["content"]) <= 30
        parts.append(out["content"])
        offset = out["next_offset"]
    assert "".join(parts) == text and len(parts) == 4
    whole = await small.read_file("s-b", "konu", "notes.md")
    assert whole["content"] == text and whole["next_offset"] is None
    assert whole["mime"].startswith("text/")
    past = await small.read_file("s-b", "konu", "notes.md", offset=10_000)
    assert (past["content"], past["next_offset"]) == ("", None)


async def test_read_file_page_is_at_most_64k(svc: Service) -> None:
    text = "x" * (64 * 1024 + 10)
    await svc.upload_text_file("s-a", "konu", "big.txt", text)
    out = await svc.read_file("s-b", "konu", "big.txt", length=10**6)
    assert len(out["content"]) == 64 * 1024 and out["next_offset"] == 64 * 1024
    rest = await svc.read_file("s-b", "konu", "big.txt", offset=out["next_offset"])
    assert rest["content"] == "x" * 10 and rest["next_offset"] is None


async def test_read_file_old_version(svc: Service) -> None:
    await svc.upload_text_file("s-a", "konu", "plan.md", "first")
    await svc.upload_text_file("s-b", "konu", "plan.md", "second")
    assert (await svc.read_file("s-a", "konu", "plan.md"))["content"] == "second"
    old = await svc.read_file("s-a", "konu", "plan.md", version=1)
    assert (old["version"], old["content"]) == (1, "first")


async def test_read_file_pdf_text(svc: Service) -> None:
    pdf = make_pdf("Hello first page", "Second page here")
    await _upload(svc, "spec.pdf", pdf)
    out = await svc.read_file("s-b", "konu", "spec.pdf")
    assert out["mime"] == "application/pdf"
    assert "--- page 2 ---\nSecond page here" in out["content"]
    assert "download_url" not in out


async def test_read_file_binary_gives_a_download_link(small: Service) -> None:
    data = make_png()
    await _upload(small, "shot.png", data)
    out = await small.read_file("s-b", "konu", "shot.png")
    assert (out["name"], out["version"], out["mime"]) == ("shot.png", 1, "image/png")
    assert "content" not in out
    url = str(out["download_url"])
    assert url.startswith("https://mcp.example.test/files/down/")
    assert out["command"] == (
        f"mkdir -p ~/ainegmcp_gelen/konu && curl -sSf -o ~/ainegmcp_gelen/konu/shot.png {url}"
    )
    path, f = await small.open_download(_down_token(out))
    assert path.read_bytes() == data and f.name == "shot.png"
    with pytest.raises(ServiceError) as exc:  # single use
        await small.open_download(_down_token(out))
    assert exc.value.code == "TICKET_INVALID"

    broken = b"%PDF-1.4\nthis is not really a pdf\n%%EOF\n"  # PDF without text
    await _upload(small, "bad.pdf", broken)
    assert "download_url" in await small.read_file("s-b", "konu", "bad.pdf")


async def test_read_file_errors(svc: Service) -> None:
    await svc.upload_text_file("s-a", "konu", "a.txt", "hi")
    cases = [
        (("s-a", "konu", "missing.txt"), {}, "FILE_NOT_FOUND"),
        (("s-a", "konu", "a.txt"), {"version": 2}, "FILE_NOT_FOUND"),
        (("s-a", "konu", "../a.txt"), {}, "INVALID_FILENAME"),
        (("s-c", "konu", "a.txt"), {}, "NOT_MEMBER"),
        (("s-a", "konu", "a.txt"), {"offset": -1}, "INVALID_ARGUMENT"),
        (("s-a", "konu", "a.txt"), {"length": 0}, "INVALID_ARGUMENT"),
    ]
    for args, kwargs, code in cases:
        with pytest.raises(ServiceError) as exc:
            await svc.read_file(*args, **kwargs)
        assert exc.value.code == code, (args, kwargs)
    for args, code in [
        (("s-a", "konu", "missing.txt"), "FILE_NOT_FOUND"),
        (("s-c", "konu", "a.txt"), "NOT_MEMBER"),
    ]:
        with pytest.raises(ServiceError) as exc:
            await svc.get_download_url(*args)
        assert exc.value.code == code


async def test_download_of_a_deleted_file(svc: Service) -> None:
    out = await svc.upload_text_file("s-a", "konu", "gone.txt", "bye")
    link = await svc.get_download_url("s-b", "konu", "gone.txt")
    async with svc.db.transaction() as c:
        await db.mark_file_deleted(c, str(out["file_id"]))
    assert svc.files is not None and svc.files.delete("konu", str(out["file_id"]))
    with pytest.raises(ServiceError) as exc:
        await svc.open_download(_down_token(link))
    assert exc.value.code == "FILE_NOT_FOUND"
    with pytest.raises(ServiceError) as exc:
        await svc.read_file("s-b", "konu", "gone.txt")
    assert exc.value.code == "FILE_NOT_FOUND"


async def test_upload_and_download_tickets_do_not_mix(small: Service) -> None:
    await small.upload_text_file("s-a", "konu", "a.txt", "hi")
    up = await small.request_upload("s-a", "konu", "b.txt", 2)
    with pytest.raises(ServiceError) as exc:
        await small.open_download(_token(up))
    assert exc.value.code == "TICKET_INVALID"
    down = await small.get_download_url("s-a", "konu", "a.txt")
    with pytest.raises(ServiceError) as exc:
        await small.receive_upload(_down_token(down), _body(b"hi"), 2)
    assert exc.value.code == "TICKET_INVALID"


async def test_http_download(base_url: str) -> None:
    """T-13 path: get_download_url over MCP, then a plain GET without the access token."""
    data = make_png()
    async with AsyncExitStack() as stack:
        a = await _client(stack, base_url, "alpha")
        b = await _client(stack, base_url, "beta")
        await _ok(a, "join", name="alpha")
        await _ok(b, "join", name="beta")
        await _ok(a, "create_room", name="konu", members=["beta"], topic="t")
        req = await _ok(a, "request_upload", room="konu", name="shot.png", size=len(data))
        async with httpx2.AsyncClient() as http:
            up = req["upload_url"].replace("http://localhost:8000", base_url)
            assert (await http.put(up, content=data)).status_code == 201
            out = await _ok(b, "read_file", room="konu", name="shot.png")
            url = out["download_url"].replace("http://localhost:8000", base_url)
            r = await http.get(url)
            assert r.status_code == 200 and r.content == data
            assert r.headers["content-disposition"] == 'attachment; filename="shot.png"'
            assert r.headers["x-content-type-options"] == "nosniff"
            assert r.headers["content-type"] == "image/png"
            assert r.headers["cache-control"] == "no-store"
            again = await http.get(url)
            assert again.status_code == 410 and again.json()["code"] == "TICKET_INVALID"
            link = await _ok(b, "get_download_url", room="konu", name="shot.png", version=1)
            assert link["size"] == len(data) and link["expires_at"].endswith("Z")
            r2 = await http.get(link["download_url"].replace("http://localhost:8000", base_url))
            assert r2.content == data
        await _ok(a, "upload_text_file", room="konu", name="n.md", content="# hi")
        text = await _ok(b, "read_file", room="konu", name="n.md")
        assert (text["content"], text["next_offset"]) == ("# hi", None)
        assert await _err(b, "read_file", room="konu", name="nope.md") == "FILE_NOT_FOUND"


# --- task 5: delete_file and send_message(attachments) -------------------------


async def test_delete_one_version(svc: Service, tmp_path: Path) -> None:
    v1 = await svc.upload_text_file("s-a", "konu", "plan.md", "first")
    await svc.upload_text_file("s-a", "konu", "plan.md", "second")
    out = await svc.delete_file("s-a", "konu", "plan.md", version=2)
    assert out["deleted_versions"] == [2]
    listed = await svc.list_files("s-b", "konu")
    assert [(f["name"], f["version"], f["versions"]) for f in listed] == [("plan.md", 1, 1)]
    assert (await svc.read_file("s-b", "konu", "plan.md"))["content"] == "first"
    with pytest.raises(ServiceError) as exc:
        await svc.read_file("s-b", "konu", "plan.md", version=2)
    assert exc.value.code == "FILE_NOT_FOUND"
    assert [p.name for p in (tmp_path / "files" / "konu").iterdir()] == [v1["file_id"]]
    # Version numbers are not reused.
    assert (await svc.upload_text_file("s-a", "konu", "plan.md", "third"))["version"] == 3


async def test_delete_all_versions_posts_system_message(svc: Service, tmp_path: Path) -> None:
    await svc.upload_text_file("s-a", "konu", "plan.md", "first")
    await svc.upload_text_file("s-a", "konu", "plan.md", "second")
    await svc.wait_for_messages("s-b", room="konu", timeout_s=0)  # read the file messages
    waiter = asyncio.create_task(svc.wait_for_messages("s-b", room="konu", timeout_s=5))
    await asyncio.sleep(0.1)
    out = await svc.delete_file("s-a", "konu", "plan.md")
    assert out["deleted_versions"] == [1, 2]
    assert await svc.list_files("s-b", "konu") == []
    assert list((tmp_path / "files" / "konu").iterdir()) == []
    got = await asyncio.wait_for(waiter, 5)
    texts = [(m["kind"], m["text"]) for m in got["messages"]]
    assert ("system", "alpha deleted plan.md (versions 1, 2).") in texts
    history = (await svc.read_history("s-b", "konu"))["messages"]
    assert history[-2]["file"] == {"name": "plan.md", "version": 2, "size": 6, "deleted": True}
    # The system message does not use the turn: alpha still writes first.
    assert (await svc.list_rooms("s-a"))[1]["your_turn"] is True
    with pytest.raises(ServiceError) as exc:
        await svc.read_file("s-b", "konu", "plan.md")
    assert exc.value.code == "FILE_NOT_FOUND"


async def test_delete_file_checks(svc: Service) -> None:
    await svc.upload_text_file("s-a", "konu", "a.txt", "hi")
    await svc.upload_text_file("s-b", "konu", "a.txt", "mine")  # v2 by beta
    cases = [
        (("s-b", "konu", "a.txt"), {}, "NOT_FILE_OWNER"),  # v1 is alpha's
        (("s-b", "konu", "a.txt"), {"version": 1}, "NOT_FILE_OWNER"),
        (("s-a", "konu", "a.txt"), {"version": 9}, "FILE_NOT_FOUND"),
        (("s-a", "konu", "none.txt"), {}, "FILE_NOT_FOUND"),
        (("s-a", "konu", "../a.txt"), {}, "INVALID_FILENAME"),
        (("s-c", "konu", "a.txt"), {}, "NOT_MEMBER"),
    ]
    for args, kwargs, code in cases:
        with pytest.raises(ServiceError) as exc:
            await svc.delete_file(*args, **kwargs)
        assert exc.value.code == code, (args, kwargs)
    assert len(await svc.list_files("s-a", "konu")) == 1  # nothing was deleted
    assert (await svc.delete_file("s-b", "konu", "a.txt", version=2))["deleted_versions"] == [2]
    await svc.close_room("s-a", "konu")
    with pytest.raises(ServiceError) as exc:
        await svc.delete_file("s-a", "konu", "a.txt")
    assert exc.value.code == "ROOM_CLOSED"


async def test_send_message_with_attachments(svc: Service) -> None:
    await svc.upload_text_file("s-b", "konu", "spec.md", "v1")
    await svc.upload_text_file("s-b", "konu", "spec.md", "v2!")
    await svc.upload_text_file("s-b", "konu", "data.csv", "a,b")
    out = await svc.send_message(
        "s-a", room="konu", text="see these", attachments=["spec.md", "data.csv", "spec.md"]
    )
    got = await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    msg = next(m for m in got["messages"] if m["seq"] == out["seq"])
    assert msg["attachments"] == [
        {"name": "spec.md", "version": 2, "size": 3},
        {"name": "data.csv", "version": 1, "size": 3},
    ]
    # A newer version later does not move the attachment; deleting marks it.
    await svc.upload_text_file("s-b", "konu", "spec.md", "v3!!")
    await svc.delete_file("s-b", "konu", "data.csv")
    history = (await svc.read_history("s-a", "konu"))["messages"]
    msg = next(m for m in history if m["seq"] == out["seq"])
    assert msg["attachments"] == [
        {"name": "spec.md", "version": 2, "size": 3},
        {"name": "data.csv", "version": 1, "size": 3, "deleted": True},
    ]


async def test_send_message_attachment_errors(svc: Service) -> None:
    await svc.upload_text_file("s-a", "konu", "a.txt", "hi")
    cases = [
        (["missing.txt"], "FILE_NOT_FOUND"),
        (["a.txt", "../x"], "INVALID_FILENAME"),
        ([f"f{i}.txt" for i in range(11)], "INVALID_ARGUMENT"),
    ]
    for names, code in cases:
        with pytest.raises(ServiceError) as exc:
            await svc.send_message("s-a", room="konu", text="x", attachments=names)
        assert exc.value.code == code, names
    # A failed send leaves no message and keeps the turn.
    sent = await svc.send_message("s-a", room="konu", text="ok", attachments=[])
    assert "attachments" not in (await svc.read_history("s-a", "konu"))["messages"][-1]
    assert sent["next_speaker"] == "beta"


async def test_mcp_delete_and_attach(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        a = await _client(stack, base_url, "alpha")
        b = await _client(stack, base_url, "beta")
        await _ok(a, "join", name="alpha")
        await _ok(b, "join", name="beta")
        await _ok(a, "create_room", name="konu", members=["beta"], topic="t")
        await _ok(a, "upload_text_file", room="konu", name="n.md", content="hi")
        await _ok(a, "send_message", room="konu", text="read it", attachments=["n.md"])
        got = await _ok(b, "wait_for_messages", room="konu", timeout_s=0)
        assert got["messages"][-1]["attachments"] == [{"name": "n.md", "version": 1, "size": 2}]
        assert await _err(b, "delete_file", room="konu", name="n.md") == "NOT_FILE_OWNER"
        out = await _ok(a, "delete_file", room="konu", name="n.md")
        assert out["deleted_versions"] == [1]
        assert await _err(b, "read_file", room="konu", name="n.md") == "FILE_NOT_FOUND"
        assert await _err(
            b, "send_message", room="konu", text="x", attachments=["n.md"]
        ) == "FILE_NOT_FOUND"


# --- task 6: quota and upload rate ----------------------------------------------


class FakeDisk:
    def __init__(self, total: int = 1000, used: int = 0) -> None:
        self.total, self.used = total, used

    def __call__(self, _path: Path) -> tuple[int, int]:
        return self.total, self.used


@pytest.fixture
async def quota(tmp_path: Path) -> AsyncIterator[tuple[Service, FakeDisk]]:
    """Room quota 100 B, total 150 B, a 1000 B disk that may be 80 % full."""
    disk = FakeDisk()
    d = await Database.open(tmp_path / "test.db")
    s = Service(
        d, Hub(),
        Limits(rate_per_min=100, upload_per_min=100, max_file_bytes=1000,
               room_quota_bytes=100, total_quota_bytes=150),
        files=FileStore(tmp_path / "files"), disk_usage=disk,
    )
    await s.start()
    await s.join("s-a", "alpha")
    await s.join("s-b", "beta")
    await s.create_room("s-a", "konu", members=["beta"], topic="one")
    await s.create_room("s-a", "konu2", members=["beta"], topic="two")
    yield s, disk
    await d.close()


async def _quota_code(coro: object) -> tuple[str, object]:
    with pytest.raises(ServiceError) as exc:
        await coro  # type: ignore[misc]
    return exc.value.code, exc.value.extra.get("scope")


async def test_room_quota(quota: tuple[Service, FakeDisk]) -> None:
    s, _ = quota
    await s.upload_text_file("s-a", "konu", "a.txt", "x" * 60)
    assert await _quota_code(s.upload_text_file("s-a", "konu", "b.txt", "x" * 41)) == (
        "QUOTA_EXCEEDED", "room",
    )
    assert await _quota_code(s.request_upload("s-a", "konu", "b.bin", 41)) == (
        "QUOTA_EXCEEDED", "room",
    )
    await s.upload_text_file("s-a", "konu", "b.txt", "x" * 40)  # exactly 100
    # Deleting frees the room quota.
    await s.delete_file("s-a", "konu", "a.txt")
    await s.upload_text_file("s-a", "konu", "c.txt", "x" * 60)


async def test_total_quota(quota: tuple[Service, FakeDisk]) -> None:
    s, _ = quota
    await s.upload_text_file("s-a", "konu", "a.txt", "x" * 100)
    await s.upload_text_file("s-a", "konu2", "b.txt", "x" * 50)
    assert await _quota_code(s.upload_text_file("s-a", "konu2", "c.txt", "x")) == (
        "QUOTA_EXCEEDED", "total",
    )


async def test_disk_full(quota: tuple[Service, FakeDisk]) -> None:
    s, disk = quota
    disk.used = 790
    await s.upload_text_file("s-a", "konu", "a.txt", "x" * 10)  # 800 of 1000
    assert await _quota_code(s.upload_text_file("s-a", "konu", "b.txt", "x" * 11)) == (
        "QUOTA_EXCEEDED", "disk",
    )
    assert await _quota_code(s.request_upload("s-a", "konu", "b.bin", 11)) == (
        "QUOTA_EXCEEDED", "disk",
    )


async def test_quota_checked_again_when_the_body_arrives(
    quota: tuple[Service, FakeDisk], tmp_path: Path
) -> None:
    s, disk = quota
    first = await s.request_upload("s-a", "konu", "a.bin", 60)
    second = await s.request_upload("s-a", "konu", "b.bin", 60)  # both fit alone
    await s.receive_upload(_token(first), _body(b"\x00" * 60), 60)
    with pytest.raises(ServiceError) as exc:
        await s.receive_upload(_token(second), _body(b"\x00" * 60), 60)
    assert (exc.value.code, exc.value.extra["scope"]) == ("QUOTA_EXCEEDED", "room")
    assert [f["name"] for f in await s.list_files("s-a", "konu")] == ["a.bin"]
    assert len(list((tmp_path / "files" / "konu").iterdir())) == 1
    # The body on disk is not counted twice: 800 used with it is still allowed.
    third = await s.request_upload("s-a", "konu2", "c.bin", 10)
    disk.used = 800
    await s.receive_upload(_token(third), _body(b"\x00" * 10), 10)


async def test_upload_rate_limit(tmp_path: Path) -> None:
    now = [0.0]
    d = await Database.open(tmp_path / "test.db")
    s = Service(
        d, Hub(), Limits(rate_per_min=100, upload_per_min=3),
        files=FileStore(tmp_path / "files"), clock=lambda: now[0],
    )
    await s.start()
    await s.join("s-a", "alpha")
    await s.join("s-b", "beta")
    await s.create_room("s-a", "konu", members=["beta"], topic="t")
    try:
        await s.upload_text_file("s-a", "konu", "a.txt", "1")
        await s.request_upload("s-a", "konu", "b.bin", 1)
        await s.upload_text_file("s-a", "konu", "c.txt", "3")
        for call in (
            s.upload_text_file("s-a", "konu", "d.txt", "4"),
            s.request_upload("s-a", "konu", "d.bin", 1),
        ):
            with pytest.raises(ServiceError) as exc:
                await call
            assert exc.value.code == "RATE_LIMITED" and exc.value.extra["retry_after_s"] == 60
        # Messages and other agents are not held back by the upload limit.
        await s.send_message("s-a", room="konu", text="still talking")
        await s.upload_text_file("s-b", "konu", "e.txt", "5")
        now[0] = 61.0
        await s.upload_text_file("s-a", "konu", "d.txt", "4")
    finally:
        await d.close()


async def test_http_upload_quota_status(tmp_path: Path) -> None:
    async with serve(tmp_path, room_quota_mb=1) as url, AsyncExitStack() as stack:
        a = await _client(stack, url, "alpha")
        await _ok(a, "join", name="alpha")
        b = await _client(stack, url, "beta")
        await _ok(b, "join", name="beta")
        await _ok(a, "create_room", name="konu", members=["beta"], topic="t")
        big = 600 * 1024
        r1 = await _ok(a, "request_upload", room="konu", name="a.bin", size=big)
        r2 = await _ok(a, "request_upload", room="konu", name="b.bin", size=big)
        async with httpx2.AsyncClient() as http:
            ok = await http.put(r1["upload_url"].replace("http://localhost:8000", url),
                                content=b"\x00" * big)
            assert ok.status_code == 201
            full = await http.put(r2["upload_url"].replace("http://localhost:8000", url),
                                  content=b"\x00" * big)
            assert full.status_code == 507 and full.json()["code"] == "QUOTA_EXCEEDED"
        assert await _err(a, "request_upload", room="konu", name="c.bin", size=big) == (
            "QUOTA_EXCEEDED"
        )


# --- task 7: cleanup job -------------------------------------------------------


async def _age(s: Service, file_id: str, days: int) -> None:
    then = db.stamp(datetime.now(UTC) - timedelta(days=days))
    async with s.db.transaction() as c:
        await c.execute("UPDATE files SET created_at = ? WHERE id = ?", (then, file_id))


async def _ttl_service(tmp_path: Path, ttl: int) -> Service:
    d = await Database.open(tmp_path / "test.db")
    s = Service(
        d, Hub(), Limits(rate_per_min=100, file_ttl_days=ttl),
        files=FileStore(tmp_path / "files"),
    )
    await s.start()
    await s.join("s-a", "alpha")
    await s.join("s-b", "beta")
    await s.create_room("s-a", "konu", members=["beta"], topic="t")
    return s


async def test_cleanup_off_deletes_no_file(tmp_path: Path) -> None:
    s = await _ttl_service(tmp_path, 0)
    try:
        old = await s.upload_text_file("s-a", "konu", "old.txt", "old")
        pend = await s.request_upload("s-a", "konu", "p.bin", 3)
        await _age(s, str(old["file_id"]), 400)
        await _age(s, str(pend["file_id"]), 400)
        out = await s.cleanup()
        assert (out["files"], out["pending"]) == (0, 0)
        assert [f["name"] for f in await s.list_files("s-a", "konu")] == ["old.txt"]
        assert (await s.read_file("s-b", "konu", "old.txt"))["content"] == "old"
        async with s.db.read() as c:
            assert (await db.get_file(c, str(pend["file_id"]))) is not None
    finally:
        await s.db.close()


async def test_cleanup_drops_old_files(tmp_path: Path) -> None:
    s = await _ttl_service(tmp_path, 7)
    try:
        old = await s.upload_text_file("s-a", "konu", "plan.md", "v1")
        new = await s.upload_text_file("s-a", "konu", "plan.md", "v2")
        pdf = make_pdf("old pdf")
        req = await s.request_upload("s-a", "konu", "spec.pdf", len(pdf))
        spec = await s.receive_upload(_token(req), _body(pdf), len(pdf))
        stale = await s.request_upload("s-a", "konu", "never.bin", 5)  # body never came
        for f, days in ((old, 8), (spec, 30), (stale, 8), (new, 5)):
            await _age(s, str(f["file_id"]), days)

        out = await s.cleanup()
        assert out == {"files": 2, "pending": 1, "tickets": 1, "rooms": 0, "warned": 0}
        files = await s.list_files("s-b", "konu")
        assert [(f["name"], f["version"], f["versions"]) for f in files] == [("plan.md", 2, 1)]
        folder = tmp_path / "files" / "konu"
        assert sorted(p.name for p in folder.iterdir()) == [new["file_id"]]  # no PDF text
        with pytest.raises(ServiceError) as exc:
            await s.read_file("s-b", "konu", "spec.pdf")
        assert exc.value.code == "FILE_NOT_FOUND"
        # Old messages keep the name, marked deleted; the stale ticket is gone.
        history = (await s.read_history("s-b", "konu"))["messages"]
        assert history[1]["file"] == {"name": "plan.md", "version": 1, "size": 2, "deleted": True}
        with pytest.raises(ServiceError) as exc:
            await s.receive_upload(_token(stale), _body(b"12345"), 5)
        assert exc.value.code == "TICKET_INVALID"
        assert await s.cleanup() == {"files": 0, "pending": 0, "tickets": 0, "rooms": 0, "warned": 0}
    finally:
        await s.db.close()


async def test_cleanup_drops_expired_tickets_even_when_off(tmp_path: Path) -> None:
    s = await _ttl_service(tmp_path, 0)
    try:
        await s.upload_text_file("s-a", "konu", "a.txt", "hi")
        await s.get_download_url("s-a", "konu", "a.txt")  # live: stays
        await s.get_download_url("s-a", "konu", "a.txt")
        async with s.db.transaction() as c:
            await c.execute(
                "UPDATE transfer_tickets SET expires_at = '2000-01-01T00:00:00.000Z' "
                "WHERE rowid = (SELECT max(rowid) FROM transfer_tickets)"
            )
        assert (await s.cleanup())["tickets"] == 1
        async with s.db.read() as c:
            rows = list(await c.execute_fetchall("SELECT count(*) FROM transfer_tickets"))
        assert rows[0][0] == 1
    finally:
        await s.db.close()


async def test_sweeper_runs_cleanup_hourly(tmp_path: Path) -> None:
    now = [0.0]
    d = await Database.open(tmp_path / "test.db")
    s = Service(d, Hub(), Limits(), files=FileStore(tmp_path / "files"), clock=lambda: now[0])
    await s.start()
    calls: list[float] = []

    async def fake_cleanup() -> dict[str, int]:
        calls.append(now[0])
        return {}

    s.cleanup = fake_cleanup  # type: ignore[method-assign]
    task = asyncio.create_task(s.run_sweeper(interval_s=0.01))
    try:
        await asyncio.sleep(0.05)
        assert calls == [0.0]  # at start, then not again within the hour
        now[0] = 3600.0
        await asyncio.sleep(0.05)
        assert calls == [0.0, 3600.0]
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await d.close()


async def test_upload_file_io_runs_off_the_event_loop(
    small: Service, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#40: writes, hashing and the final move run in worker threads, in batches."""
    loop_thread = threading.get_ident()
    threads: list[tuple[str, int]] = []
    write_chunks = service_module._write_chunks

    def spy_write(out: Any, hasher: Any, chunks: list[bytes]) -> None:
        threads.append(("write", threading.get_ident()))
        write_chunks(out, hasher, chunks)

    commit = FileStore.commit

    def spy_commit(self: FileStore, tmp: Path, room: str, file_id: str) -> Path:
        threads.append(("commit", threading.get_ident()))
        return commit(self, tmp, room, file_id)

    monkeypatch.setattr(service_module, "_write_chunks", spy_write)
    monkeypatch.setattr(service_module, "UPLOAD_FLUSH_BYTES", 10)
    monkeypatch.setattr(FileStore, "commit", spy_commit)
    data = bytes(range(256)) * 3
    req = await small.request_upload("s-a", "konu", "big.bin", len(data))
    chunks = [data[i : i + 7] for i in range(0, len(data), 7)]
    out = await small.receive_upload(_token(req), _body(*chunks), len(data))

    assert out["sha256"] == hashlib.sha256(data).hexdigest()
    assert (tmp_path / "files" / "konu" / str(out["file_id"])).read_bytes() == data
    writes = [t for kind, t in threads if kind == "write"]
    assert len(writes) == math.ceil(len(chunks) / 2)  # 7-byte chunks, 10-byte batches
    assert [kind for kind, _ in threads].count("commit") == 1
    assert all(t != loop_thread for _, t in threads)


async def test_failed_upload_leaves_no_files(small: Service, tmp_path: Path) -> None:
    req = await small.request_upload("s-a", "konu", "short.bin", 10)
    with pytest.raises(ServiceError) as exc:
        await small.receive_upload(_token(req), _body(b"12345"), None)
    assert exc.value.code == "SIZE_MISMATCH"
    assert list((tmp_path / "files" / "konu").iterdir()) == []
