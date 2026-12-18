import asyncio
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ainegmcp import db
from ainegmcp.db import Database


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    d = await Database.open(tmp_path / "data" / "test.db")
    yield d
    await d.close()


async def _seed(d: Database) -> None:
    async with d.transaction() as c:
        await db.upsert_agent(c, "alice", about="claude code")
        await db.upsert_agent(c, "bob")
        await db.create_room(
            c, "r1", kind="conversation", turn_policy="alternate",
            created_by="alice", topic="t", turn_holder="alice",
        )
        await db.add_member(c, "r1", "alice")
        await db.add_member(c, "r1", "bob")


def _later(seconds: int) -> str:
    t = datetime.now(UTC) + timedelta(seconds=seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# --- migrations and pragmas -------------------------------------------------


async def test_open_applies_migrations_and_pragmas(database: Database) -> None:
    assert await database.schema_version() == len(db._migrations())
    async with database.read() as c:
        assert (await (await c.execute("PRAGMA journal_mode")).fetchone())[0] == "wal"
        assert (await (await c.execute("PRAGMA foreign_keys")).fetchone())[0] == 1
        tables = {r[0] for r in await (await c.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")).fetchall()}
        assert (await db.get_agent(c, db.SYSTEM_AGENT)) is not None
    assert {"agents", "rooms", "members", "messages", "files", "transfer_tickets"} <= tables


async def test_reopen_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    first = await Database.open(path)
    await first.close()
    second = await Database.open(path)
    assert await second.migrate() == len(db._migrations())
    await second.close()


async def test_transaction_rolls_back_on_error(database: Database) -> None:
    with pytest.raises(RuntimeError):
        async with database.transaction() as c:
            await db.upsert_agent(c, "ghost")
            raise RuntimeError("boom")
    async with database.read() as c:
        assert await db.get_agent(c, "ghost") is None


# --- agents -----------------------------------------------------------------


async def test_upsert_agent_keeps_about_and_binds_session(database: Database) -> None:
    async with database.transaction() as c:
        a = await db.upsert_agent(c, "alice", about="claude code", session_id="s1")
        b = await db.upsert_agent(c, "alice", session_id="s2")
    assert (a.about, a.session_id) == ("claude code", "s1")
    assert (b.about, b.session_id, b.created_at) == ("claude code", "s2", a.created_at)
    async with database.read() as c:
        assert (await db.get_agent_by_session(c, "s2")).name == "alice"
        assert [x.name for x in await db.list_agents(c)] == ["alice"]


async def test_about_length_limit(database: Database) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction() as c:
            await db.upsert_agent(c, "alice", about="x" * 281)


# --- rooms and members ------------------------------------------------------


async def test_room_create_update_and_membership(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        room = await db.get_room(c, "r1")
        assert room.turn_holder == "alice" and room.turn_since is not None
        assert room.status == "open" and room.max_turns == 50
        closed = await db.update_room(c, "r1", status="closed", closed_reason="agreed", summary="s")
        assert (closed.status, closed.closed_reason, closed.summary) == ("closed", "agreed", "s")
        with pytest.raises(ValueError):
            await db.update_room(c, "r1", created_by="bob")
        with pytest.raises(LookupError):
            await db.update_room(c, "nope", status="closed")
        assert [m.agent for m in await db.list_members(c, "r1")] == ["alice", "bob"]
        assert [r.name for r in await db.list_rooms_for_agent(c, "bob")] == ["r1"]
        assert await db.list_rooms(c, status="open") == []


async def test_duplicate_room_and_bad_values_rejected(database: Database) -> None:
    await _seed(database)
    for kwargs in (
        {"name": "r1", "kind": "conversation"},
        {"name": "r2", "kind": "chat"},
    ):
        with pytest.raises(sqlite3.IntegrityError):
            async with database.transaction() as c:
                await db.create_room(c, turn_policy="alternate", created_by="alice", **kwargs)
    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction() as c:
            await db.update_room(c, "r1", closed_reason="bored")


async def test_foreign_keys_enforced(database: Database) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction() as c:
            await db.create_room(c, "r", kind="lobby", turn_policy="free", created_by="nobody")


async def test_add_member_is_idempotent_and_cursor_only_moves_forward(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        assert await db.advance_cursor(c, "r1", "bob", 5) == 5
        assert await db.advance_cursor(c, "r1", "bob", 3) == 5
        again = await db.add_member(c, "r1", "bob")
        assert again.cursor == 5
        with pytest.raises(LookupError):
            await db.advance_cursor(c, "r1", "carol", 1)


async def test_member_order_is_invite_order(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        await db.upsert_agent(c, "aaron")  # sorts first by name, joins last
        await db.add_member(c, "r1", "aaron")
        await db.add_member(c, "r1", "alice")  # already a member: keeps its place
        members = await db.list_members(c, "r1")
    assert [(m.agent, m.position) for m in members] == [("alice", 1), ("bob", 2), ("aaron", 3)]


async def test_migration_0002_keeps_old_rows(tmp_path: Path) -> None:
    """A phase 1 database opens with 0002: member order follows insert order."""
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    for statement in db._split_sql(db._migrations()[0][1]):
        conn.execute(statement)
    conn.execute("PRAGMA user_version = 1")
    now = "2026-12-09T00:00:00.000Z"
    conn.execute("INSERT INTO agents (name, created_at, last_seen) VALUES ('zed', ?, ?)", (now, now))
    conn.execute("INSERT INTO agents (name, created_at, last_seen) VALUES ('amy', ?, ?)", (now, now))
    conn.execute(
        "INSERT INTO rooms (name, kind, turn_policy, created_by, created_at) "
        "VALUES ('r1', 'conversation', 'alternate', 'zed', ?)",
        (now,),
    )
    conn.execute("INSERT INTO members (room, agent, joined_at) VALUES ('r1', 'zed', ?)", (now,))
    conn.execute("INSERT INTO members (room, agent, joined_at) VALUES ('r1', 'amy', ?)", (now,))
    conn.execute(
        "INSERT INTO messages (room, seq, sender, kind, text, created_at) "
        "VALUES ('r1', 1, 'zed', 'text', 'hi', ?)",
        (now,),
    )
    conn.commit()
    conn.close()

    d = await Database.open(path)
    try:
        assert await d.schema_version() == len(db._migrations())
        async with d.read() as c:
            assert [m.agent for m in await db.list_members(c, "r1")] == ["zed", "amy"]
            assert (await db.get_message(c, "r1", 1)).to_agent is None
    finally:
        await d.close()


# --- messages ---------------------------------------------------------------


async def test_append_assigns_seq_per_room(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        await db.create_room(c, "lobby", kind="lobby", turn_policy="free", created_by="system")
        m1 = await db.append_message(c, "r1", sender="alice", text="hi", attachments=["f1"])
        m2 = await db.append_message(c, "r1", sender="bob", text="yo", reply_to=1)
        l1 = await db.append_message(c, "lobby", sender="system", kind="system", text="joined")
    assert (m1.seq, m2.seq, l1.seq) == (1, 2, 1)
    assert m1.attachments == ["f1"] and m2.attachments is None and m2.reply_to == 1
    assert m1.to_agent is None
    async with database.read() as c:
        assert await db.last_seq(c, "r1") == 2
        assert await db.last_seq(c, "empty") == 0
        assert [m.seq for m in await db.messages_after(c, "r1", 0, exclude_sender="alice")] == [2]
        assert [m.seq for m in await db.recent_messages(c, "r1", limit=1)] == [2]
        assert [m.seq for m in await db.recent_messages(c, "r1", before_seq=2)] == [1]
        assert await db.count_unread(c, "r1", "alice") == 1  # bob's message only
        assert await db.count_unread(c, "r1", "bob") == 1
        assert await db.count_unread(c, "r1", "carol") == 0  # not a member
        assert (await db.get_message(c, "r1", 1)).text == "hi"
        assert await db.count_turns(c, "r1") == 2
        assert await db.count_turns(c, "lobby") == 0
        assert await db.last_message_at(c, "r1") == m2.created_at


async def test_seq_unique_under_concurrent_writes(database: Database) -> None:
    await _seed(database)

    async def write(i: int) -> int:
        async with database.transaction() as c:
            before = await db.last_seq(c, "r1")
            await asyncio.sleep(0)  # yield inside the transaction on purpose
            m = await db.append_message(c, "r1", sender="alice", text=str(i))
            assert m.seq == before + 1
            return m.seq

    seqs = await asyncio.gather(*(write(i) for i in range(50)))
    assert sorted(seqs) == list(range(1, 51))


async def test_seq_unique_across_two_connections(tmp_path: Path) -> None:
    """Two processes (or connections) on one file: BEGIN IMMEDIATE serializes them."""
    path = tmp_path / "shared.db"
    first = await Database.open(path)
    second = await Database.open(path)
    await _seed(first)

    async def burst(d: Database, sender: str) -> list[int]:
        out = []
        for _ in range(25):
            async with d.transaction() as c:
                out.append((await db.append_message(c, "r1", sender=sender, text="x")).seq)
        return out

    a, b = await asyncio.gather(burst(first, "alice"), burst(second, "bob"))
    assert sorted(a + b) == list(range(1, 51))
    await first.close()
    await second.close()


async def test_message_constraints(database: Database) -> None:
    await _seed(database)
    bad = [
        {"text": "x" * 16385},
        {"intent": "PROPOSE_CLOSE"},                     # summary missing
        {"intent": "CONTINUE", "summary": "s"},           # summary without proposal
        {"intent": "PROPOSE_CLOSE", "summary": "x" * 8193},
        {"kind": "system", "intent": "ACCEPT_CLOSE"},     # intent only on text
        {"kind": "file"},                                 # file_id missing
        {"intent": "DONE"},
    ]
    for kwargs in bad:
        with pytest.raises(sqlite3.IntegrityError):
            async with database.transaction() as c:
                await db.append_message(c, "r1", sender="alice", **kwargs)
    async with database.transaction() as c:
        ok = await db.append_message(
            c, "r1", sender="alice", text="ü" * 8192, intent="PROPOSE_CLOSE", summary="done"
        )
    assert ok.seq == 1 and ok.summary == "done"


# --- files and tickets ------------------------------------------------------


async def test_file_versions_ready_and_soft_delete(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        f1 = await db.create_file(c, "01A", "r1", "spec.pdf", uploader="alice", note="v1")
        f2 = await db.create_file(c, "01B", "r1", "spec.pdf", uploader="bob")
        assert (f1.version, f2.version, f1.status) == (1, 2, "pending")
        assert await db.find_file(c, "r1", "spec.pdf") is None
        await db.mark_file_ready(c, "01A", size=10, sha256="a" * 64, mime="application/pdf")
        await db.mark_file_ready(c, "01B", size=20, sha256="b" * 64, mime="application/pdf")
        with pytest.raises(LookupError):
            await db.mark_file_ready(c, "01A", size=1, sha256="c", mime="x")
        msg = await db.append_message(c, "r1", sender="alice", kind="file", file_id="01A")
        assert (await db.find_file(c, "r1", "spec.pdf")).id == "01B"
        assert (await db.find_file(c, "r1", "spec.pdf", version=1)).id == "01A"
        assert await db.room_usage_bytes(c, "r1") == 30
        assert await db.count_file_names(c, "r1") == 1  # two versions, one name
        await db.mark_file_deleted(c, "01B")
        with pytest.raises(LookupError):
            await db.mark_file_deleted(c, "01B")
        assert (await db.find_file(c, "r1", "spec.pdf")).id == "01A"
        assert [f.id for f in await db.list_files(c, "r1")] == ["01A"]
        assert await db.total_usage_bytes(c) == 10
        f3 = await db.create_file(c, "01C", "r1", "spec.pdf", uploader="alice")
        assert f3.version == 3  # versions never reuse a deleted number
        assert (await db.get_message(c, "r1", msg.seq)).file_id == "01A"


async def test_ticket_single_use_and_expiry(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        await db.create_file(c, "01A", "r1", "a.txt", uploader="alice")
        await db.create_ticket(c, "h-ok", kind="upload", file_id="01A", agent="alice",
                               expires_at=_later(600), max_size=100)
        await db.create_ticket(c, "h-old", kind="upload", file_id="01A", agent="alice",
                               expires_at=_later(-1))
        assert await db.use_ticket(c, "h-ok", "download") is None   # wrong kind
        t = await db.use_ticket(c, "h-ok", "upload")
        assert t is not None and t.used_at is not None and t.max_size == 100
        assert await db.use_ticket(c, "h-ok", "upload") is None     # used
        assert await db.use_ticket(c, "h-old", "upload") is None    # expired
        assert await db.use_ticket(c, "missing", "upload") is None
        assert await db.delete_expired_tickets(c) == 2


async def test_ticket_used_once_under_concurrency(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        await db.create_file(c, "01A", "r1", "a.txt", uploader="alice")
        await db.create_ticket(c, "h", kind="download", file_id="01A", agent="bob",
                               expires_at=_later(600))

    async def take() -> bool:
        async with database.transaction() as c:
            return await db.use_ticket(c, "h", "download") is not None

    results = await asyncio.gather(*(take() for _ in range(10)))
    assert results.count(True) == 1


async def test_message_keeps_addressee(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        sent = await db.append_message(c, "r1", sender="alice", text="bob?", to_agent="bob")
        with pytest.raises(sqlite3.IntegrityError):
            await db.append_message(c, "r1", sender="alice", text="x", to_agent="nobody")
    async with database.read() as c:
        assert (await db.get_message(c, "r1", sent.seq)).to_agent == "bob"


# --- batched list queries (#40) -------------------------------------------------


async def test_room_summaries_match_per_room_queries(database: Database) -> None:
    await _seed(database)
    async with database.transaction() as c:
        await db.upsert_agent(c, "carol")
        await db.create_room(
            c, "r2", kind="conversation", turn_policy="free", created_by="bob",
        )
        await db.add_member(c, "r2", "carol")
        await db.add_member(c, "r2", "bob")
        await db.create_room(
            c, "empty", kind="conversation", turn_policy="free", created_by="bob",
        )
        await db.append_message(c, "r1", sender="alice", text="a")
        await db.append_message(c, "r1", sender="bob", text="b")
        await db.append_message(c, "r1", sender=db.SYSTEM_AGENT, kind="system", text="s")
        await db.append_message(c, "r2", sender="carol", text="c")
    names = ["r1", "r2", "empty", "missing"]
    async with database.read() as c:
        got = await db.room_summaries(c, names)
        for name in names:
            members = [m.agent for m in await db.list_members(c, name)]
            assert got[name] == db.RoomSummary(
                members, await db.count_turns(c, name), await db.last_message_at(c, name)
            ), name
        assert got["r1"].turns == 2 and got["r2"].members == ["carol", "bob"]
        assert await db.room_summaries(c, []) == {}


async def test_owner_queries(database: Database) -> None:
    async with database.transaction() as c:
        ayse = await db.create_user(c, "ayse", "hash")
        mert = await db.create_user(c, "mert", "hash")
        for name, owner in (("a1", ayse), ("a2", ayse), ("m1", mert)):
            await db.claim_agent(c, name, owner.id)
        await db.upsert_agent(c, "free")
        await db.issue_agent_token(c, "h-a1-old", "a1")
        await db.issue_agent_token(c, "h-a1", "a1")  # revokes the old one
        await db.issue_agent_token(c, "h-m1", "m1")
    async with database.read() as c:
        assert await db.owned_agent_counts(c) == {ayse.id: 2, mert.id: 1}
        tokens = await db.live_tokens_of_owner(c, ayse.id)
        assert list(tokens) == ["a1"] and tokens["a1"].token_hash == "h-a1"
        assert tokens["a1"] == await db.live_agent_token(c, "a1")
