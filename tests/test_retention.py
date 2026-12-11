"""Retention job (Phase 4, task 1; OQ-006, docs/architecture/file-sharing.md)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from ainegmcp import db, transcript
from ainegmcp.db import Database
from ainegmcp.files import FileStore
from ainegmcp.hub import Hub
from ainegmcp.service import Limits, Service


async def _service(tmp_path: Path, *, files: int = 7, rooms: int = 7) -> Service:
    d = await Database.open(tmp_path / "test.db")
    s = Service(
        d, Hub(),
        Limits(rate_per_min=100, file_ttl_days=files, closed_room_ttl_days=rooms),
        files=FileStore(tmp_path / "files"),
    )
    await s.start()
    await s.join("s-a", "alpha")
    await s.join("s-b", "beta")
    return s


def _ago(**delta: float) -> str:
    return db.stamp(datetime.now(UTC) - timedelta(**delta))


async def _set(s: Service, sql: str, *params: object) -> None:
    async with s.db.transaction() as c:
        await c.execute(sql, params)


async def _agreed_room(s: Service, name: str) -> None:
    """A room with a file and two turns, closed by agreement."""
    await s.create_room("s-a", name, members=["beta"], topic="t")
    await s.upload_text_file("s-a", name, "notes.md", "hello")
    await s.send_message("s-a", room=name, text="done?", intent="PROPOSE_CLOSE", summary="ok")
    await s.send_message("s-b", room=name, text="yes", intent="ACCEPT_CLOSE")


async def _count(s: Service, table: str, room: str) -> int:
    async with s.db.read() as c:
        rows = list(await c.execute_fetchall(
            f"SELECT count(*) FROM {table} WHERE room = ?", (room,)
        ))
    return int(rows[0][0])


async def test_closing_stamps_closed_at(tmp_path: Path) -> None:
    s = await _service(tmp_path)
    try:
        await _agreed_room(s, "konu")
        async with s.db.read() as c:
            room = await db.get_room(c, "konu")
        assert room is not None and room.status == "closed" and room.closed_at is not None
        assert room.purged_at is None
    finally:
        await s.db.close()


async def test_young_rooms_and_files_stay(tmp_path: Path) -> None:
    s = await _service(tmp_path)
    try:
        await _agreed_room(s, "konu")
        await _set(s, "UPDATE rooms SET closed_at = ? WHERE name = 'konu'", _ago(days=6))
        await _set(s, "UPDATE files SET created_at = ?", _ago(days=5))
        out = await s.cleanup()
        assert out == {"files": 0, "pending": 0, "tickets": 0, "rooms": 0, "warned": 0}
        assert await _count(s, "messages", "konu") > 0
        assert await _count(s, "files", "konu") == 1
    finally:
        await s.db.close()


async def test_old_closed_room_is_purged(tmp_path: Path) -> None:
    s = await _service(tmp_path)
    try:
        await _agreed_room(s, "konu")
        await _agreed_room(s, "yeni")
        await _set(s, "UPDATE rooms SET closed_at = ? WHERE name = 'konu'", _ago(days=8))
        before = await transcript.load(s.db, "konu")
        assert before is not None

        out = await s.cleanup()
        assert out["rooms"] == 1
        assert await _count(s, "messages", "konu") == 0
        assert await _count(s, "files", "konu") == 0
        assert not (tmp_path / "files" / "konu").exists()
        # The other room is untouched.
        assert await _count(s, "messages", "yeni") > 0
        assert (tmp_path / "files" / "yeni").is_dir()

        # The room, members and summary stay; the transcript says what happened.
        after = await transcript.load(s.db, "konu")
        assert after is not None
        assert after.members == ["alpha", "beta"]
        out_json = transcript.to_json(after)
        assert out_json["summary"] == "ok" and out_json["closed_reason"] == "agreed"
        assert out_json["turns"] == before.turns == 2
        assert out_json["messages"] == [] and out_json["purged_at"] is not None
        md = transcript.to_markdown(after)
        assert "> ok" in md and "Messages and files deleted (retention)" in md
        assert "## Messages (0)" in md

        assert (await s.cleanup())["rooms"] == 0  # purged once
    finally:
        await s.db.close()


async def test_room_ttl_zero_keeps_closed_rooms(tmp_path: Path) -> None:
    s = await _service(tmp_path, files=0, rooms=0)
    try:
        await _agreed_room(s, "konu")
        await _set(s, "UPDATE rooms SET closed_at = ? WHERE name = 'konu'", _ago(days=400))
        await _set(s, "UPDATE files SET created_at = ?", _ago(days=400))
        out = await s.cleanup()
        assert (out["rooms"], out["files"], out["warned"]) == (0, 0, 0)
        assert await _count(s, "messages", "konu") > 0
        assert (tmp_path / "files" / "konu").is_dir()
    finally:
        await s.db.close()


async def test_warning_is_written_once_per_file(tmp_path: Path) -> None:
    s = await _service(tmp_path)
    try:
        await s.create_room("s-a", "acik", members=["beta"], topic="t")
        soon = await s.upload_text_file("s-a", "acik", "plan.md", "v1")
        later = await s.upload_text_file("s-b", "acik", "data.csv", "a,b")
        await _set(s, "UPDATE files SET created_at = ? WHERE id = ?", _ago(days=6, hours=12),
                   soon["file_id"])
        await _set(s, "UPDATE files SET created_at = ? WHERE id = ?", _ago(days=5),
                   later["file_id"])
        # A file in a closed room gets no warning: nobody reads it.
        await _agreed_room(s, "kapali")
        await _set(s, "UPDATE files SET created_at = ? WHERE room = 'kapali'",
                   _ago(days=6, hours=12))
        closed_before = await _count(s, "messages", "kapali")

        out = await s.cleanup()
        assert (out["warned"], out["files"]) == (1, 0)
        history = (await s.read_history("s-b", "acik"))["messages"]
        warnings = [m for m in history if m["sender"] == "system" and "Retention" in m["text"]]
        assert len(warnings) == 1
        assert "plan.md (v1)" in warnings[0]["text"] and "data.csv" not in warnings[0]["text"]
        assert await _count(s, "messages", "kapali") == closed_before  # no warning

        assert (await s.cleanup())["warned"] == 0  # once
        history = (await s.read_history("s-b", "acik"))["messages"]
        assert sum("Retention" in m["text"] for m in history) == 1
    finally:
        await s.db.close()


async def test_file_ttl_zero_writes_no_warning(tmp_path: Path) -> None:
    s = await _service(tmp_path, files=0)
    try:
        await s.create_room("s-a", "acik", members=["beta"], topic="t")
        await s.upload_text_file("s-a", "acik", "plan.md", "v1")
        await _set(s, "UPDATE files SET created_at = ?", _ago(days=400))
        assert (await s.cleanup())["warned"] == 0
        assert [f["name"] for f in await s.list_files("s-b", "acik")] == ["plan.md"]
    finally:
        await s.db.close()


async def test_migration_backfills_closed_at(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    for _, sql in db._migrations()[:3]:  # a phase 3 database
        for statement in db._split_sql(sql):
            conn.execute(statement)
    conn.commit()
    conn.executescript(
        """
        INSERT INTO agents (name, created_at, last_seen) VALUES ('a', 'x', 'x');
        INSERT INTO rooms (name, kind, turn_policy, status, closed_reason, created_by, created_at)
        VALUES ('r1', 'conversation', 'alternate', 'closed', 'agreed', 'a',
                '2026-01-01T00:00:00.000Z');
        INSERT INTO messages (room, seq, sender, kind, text, created_at)
        VALUES ('r1', 1, 'a', 'text', 'hi', '2026-01-02T00:00:00.000Z');
        INSERT INTO rooms (name, kind, turn_policy, status, closed_reason, created_by, created_at)
        VALUES ('r2', 'conversation', 'alternate', 'closed', 'idle', 'a',
                '2026-01-03T00:00:00.000Z');
        INSERT INTO rooms (name, kind, turn_policy, created_by, created_at)
        VALUES ('r3', 'conversation', 'alternate', 'a', '2026-01-04T00:00:00.000Z');
        PRAGMA user_version = 3;
        """
    )
    conn.close()
    d = await Database.open(path)
    try:
        async with d.read() as c:
            got = {r.name: r.closed_at for r in await db.list_rooms(c)}
        assert got["r1"] == "2026-01-02T00:00:00.000Z"  # last message
        assert got["r2"] == "2026-01-03T00:00:00.000Z"  # no message: created_at
        assert got["r3"] is None  # open
    finally:
        await d.close()
