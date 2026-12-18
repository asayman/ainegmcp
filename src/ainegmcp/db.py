"""SQLite access: connection, migrations and repository functions.

One `Database` owns one aiosqlite connection. Every use of the connection goes
through `db.transaction()` (writes, `BEGIN IMMEDIATE`) or `db.read()`, and both
hold an asyncio lock. Coroutines therefore never interleave statements inside
one transaction, and the service layer can run "check turn, assign seq, insert"
as one unit (docs/architecture/data-model.md, "Kurallar").

`BEGIN IMMEDIATE` plus `busy_timeout` also keep a second process (an admin
script, a backup) from breaking `seq` order.

Repository functions take the connection that `transaction()` or `read()`
yields, so the caller decides the transaction boundary.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

import aiosqlite

SYSTEM_AGENT = "system"
BUSY_TIMEOUT_MS = 5000

Conn = aiosqlite.Connection


def utcnow() -> str:
    """Current UTC time, same text format as the schema's strftime default."""
    return stamp(datetime.now(UTC))


def stamp(t: datetime) -> str:
    """A UTC time in the schema's text format (sorts as text)."""
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# --- Rows -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Agent:
    name: str
    about: str
    session_id: str | None
    created_at: str
    last_seen: str
    owner_id: int | None = None


@dataclass(frozen=True, slots=True)
class Room:
    name: str
    topic: str
    kind: str
    max_turns: int
    turn_policy: str
    turn_holder: str | None
    turn_since: str | None
    open_proposal_seq: int | None
    rejected_proposals: int
    summary: str | None
    status: str
    closed_reason: str | None
    created_by: str
    created_at: str
    accepted_by: str | None = None
    closed_at: str | None = None
    purged_at: str | None = None
    turns_at_purge: int | None = None

    @property
    def accepted(self) -> list[str]:
        """Members that accepted the open close proposal (ADR-011)."""
        return self.accepted_by.split(",") if self.accepted_by else []


@dataclass(frozen=True, slots=True)
class Member:
    room: str
    agent: str
    cursor: int
    joined_at: str
    position: int


@dataclass(frozen=True, slots=True)
class Message:
    id: int
    room: str
    seq: int
    sender: str
    kind: str
    text: str
    intent: str
    summary: str | None
    file_id: str | None
    reply_to: int | None
    attachments: list[str] | None
    created_at: str
    to_agent: str | None = None


@dataclass(frozen=True, slots=True)
class FileRecord:
    id: str
    room: str
    name: str
    version: int
    size: int | None
    sha256: str | None
    mime: str | None
    uploader: str
    note: str | None
    status: str
    text_cache: str | None
    created_at: str
    warned_at: str | None = None


@dataclass(frozen=True, slots=True)
class Ticket:
    token_hash: str
    kind: str
    file_id: str
    agent: str
    max_size: int | None
    expires_at: str
    used_at: str | None
    reply_to: int | None


@dataclass(frozen=True, slots=True)
class User:
    id: int
    username: str
    password_hash: str
    created_at: str
    disabled_at: str | None
    is_admin: int = 0  # ADR-013: 1 for the single admin account


@dataclass(frozen=True, slots=True)
class Invite:
    token_hash: str
    purpose: str
    user_id: int | None
    created_at: str
    expires_at: str
    used_at: str | None


@dataclass(frozen=True, slots=True)
class AgentToken:
    token_hash: str
    agent_name: str
    created_at: str
    last_used_at: str | None
    revoked_at: str | None


def _agent(row: aiosqlite.Row) -> Agent:
    return Agent(**dict(row))


def _room(row: aiosqlite.Row) -> Room:
    return Room(**dict(row))


def _member(row: aiosqlite.Row) -> Member:
    return Member(**dict(row))


def _message(row: aiosqlite.Row) -> Message:
    data = dict(row)
    raw = data["attachments"]
    data["attachments"] = json.loads(raw) if raw is not None else None
    return Message(**data)


def _file(row: aiosqlite.Row) -> FileRecord:
    return FileRecord(**dict(row))


def _ticket(row: aiosqlite.Row) -> Ticket:
    return Ticket(**dict(row))


def _user(row: aiosqlite.Row) -> User:
    return User(**dict(row))


def _invite(row: aiosqlite.Row) -> Invite:
    return Invite(**dict(row))


def _agent_token(row: aiosqlite.Row) -> AgentToken:
    return AgentToken(**dict(row))


# --- Connection and migrations ---------------------------------------------


def _migrations() -> list[tuple[int, str]]:
    """(version, sql) pairs from ainegmcp/migrations/NNNN_*.sql, in order."""
    folder = resources.files("ainegmcp").joinpath("migrations")
    found = []
    for entry in folder.iterdir():
        if entry.name.endswith(".sql"):
            found.append((int(entry.name.split("_", 1)[0]), entry.read_text("utf-8")))
    found.sort()
    versions = [v for v, _ in found]
    if versions != list(range(1, len(versions) + 1)):
        raise RuntimeError(f"migration numbers must be 1..n without gaps: {versions}")
    return found


class Database:
    def __init__(self, conn: Conn) -> None:
        self._conn = conn
        self._lock = asyncio.Lock()

    @classmethod
    async def open(cls, path: Path | str) -> Database:
        """Open (and create) the database, set pragmas and apply migrations."""
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None: no implicit transactions, we issue BEGIN ourselves.
        conn = await aiosqlite.connect(str(path), isolation_level=None)
        conn.row_factory = aiosqlite.Row
        await conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        await conn.execute("PRAGMA journal_mode = WAL")
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("PRAGMA synchronous = NORMAL")
        db = cls(conn)
        await db.migrate()
        return db

    async def close(self) -> None:
        await self._conn.close()

    async def schema_version(self) -> int:
        async with self.read() as conn:
            cur = await conn.execute("PRAGMA user_version")
            row = await cur.fetchone()
            assert row is not None  # PRAGMA user_version always returns one row
            return int(row[0])

    async def migrate(self) -> int:
        """Apply pending migrations, each in its own transaction. Returns the version."""
        current = await self.schema_version()
        for version, sql in _migrations():
            if version <= current:
                continue
            async with self.transaction() as conn:
                # executescript() would COMMIT first; run statements one by one instead.
                for statement in _split_sql(sql):
                    await conn.execute(statement)
                await conn.execute(f"PRAGMA user_version = {version}")
            current = version
        return current

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Conn]:
        """Write transaction: BEGIN IMMEDIATE, COMMIT on success, ROLLBACK on error."""
        async with self._lock:
            await self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                await self._conn.rollback()
                raise
            await self._conn.commit()

    @asynccontextmanager
    async def read(self) -> AsyncIterator[Conn]:
        """Read-only access. Holds the lock so it never sees a half-done transaction."""
        async with self._lock:
            yield self._conn


def _split_sql(script: str) -> Iterable[str]:
    """Split a migration file into statements. Migrations must not use triggers."""
    lines = [line for line in script.splitlines() if not line.lstrip().startswith("--")]
    for statement in "\n".join(lines).split(";"):
        if statement.strip():
            yield statement


async def _one(conn: Conn, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
    cur = await conn.execute(sql, tuple(params))
    return await cur.fetchone()


async def _all(conn: Conn, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
    cur = await conn.execute(sql, tuple(params))
    return list(await cur.fetchall())


# --- agents -----------------------------------------------------------------


async def upsert_agent(
    conn: Conn, name: str, *, about: str | None = None, session_id: str | None = None
) -> Agent:
    """Create the agent or update it.

    `about=None` keeps the stored text. `session_id` is always written (None unbinds).
    """
    now = utcnow()
    row = await _one(
        conn,
        """
        INSERT INTO agents (name, about, session_id, created_at, last_seen)
        VALUES (?, coalesce(?, ''), ?, ?, ?)
        ON CONFLICT (name) DO UPDATE SET
            about = coalesce(?, about),
            session_id = excluded.session_id,
            last_seen = excluded.last_seen
        RETURNING *
        """,
        (name, about, session_id, now, now, about),
    )
    assert row is not None
    return _agent(row)


async def get_agent(conn: Conn, name: str) -> Agent | None:
    row = await _one(conn, "SELECT * FROM agents WHERE name = ?", (name,))
    return _agent(row) if row else None


async def get_agent_by_session(conn: Conn, session_id: str) -> Agent | None:
    row = await _one(conn, "SELECT * FROM agents WHERE session_id = ?", (session_id,))
    return _agent(row) if row else None


async def set_agent_session(conn: Conn, name: str, session_id: str | None) -> None:
    await conn.execute(
        "UPDATE agents SET session_id = ?, last_seen = ? WHERE name = ?",
        (session_id, utcnow(), name),
    )


async def touch_agent(conn: Conn, name: str) -> None:
    await conn.execute("UPDATE agents SET last_seen = ? WHERE name = ?", (utcnow(), name))


async def list_agents(conn: Conn) -> list[Agent]:
    rows = await _all(conn, "SELECT * FROM agents WHERE name != ? ORDER BY name", (SYSTEM_AGENT,))
    return [_agent(r) for r in rows]


# --- rooms ------------------------------------------------------------------

_ROOM_UPDATABLE = frozenset(
    {
        "topic",
        "max_turns",
        "turn_holder",
        "turn_since",
        "open_proposal_seq",
        "rejected_proposals",
        "summary",
        "status",
        "closed_reason",
        "accepted_by",
    }
)


async def create_room(
    conn: Conn,
    name: str,
    *,
    kind: str,
    turn_policy: str,
    created_by: str,
    topic: str = "",
    max_turns: int = 50,
    turn_holder: str | None = None,
) -> Room:
    """Insert a room. Raises sqlite3.IntegrityError if the name exists."""
    now = utcnow()
    row = await _one(
        conn,
        """
        INSERT INTO rooms (name, topic, kind, max_turns, turn_policy, turn_holder,
                           turn_since, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING *
        """,
        (
            name,
            topic,
            kind,
            max_turns,
            turn_policy,
            turn_holder,
            now if turn_holder else None,
            created_by,
            now,
        ),
    )
    assert row is not None
    return _room(row)


async def get_room(conn: Conn, name: str) -> Room | None:
    row = await _one(conn, "SELECT * FROM rooms WHERE name = ?", (name,))
    return _room(row) if row else None


async def update_room(conn: Conn, name: str, **fields: Any) -> Room:
    """Set the given columns. Only turn, proposal, status and topic fields are allowed.

    Closing a room (`status="closed"`) also stamps `closed_at`.
    """
    unknown = fields.keys() - _ROOM_UPDATABLE
    if unknown or not fields:
        raise ValueError(f"cannot update room columns: {sorted(unknown) or 'none given'}")
    if fields.get("status") == "closed":
        fields = {**fields, "closed_at": utcnow()}  # the retention clock (OQ-006)
    assignments = ", ".join(f"{column} = ?" for column in fields)
    row = await _one(
        conn,
        f"UPDATE rooms SET {assignments} WHERE name = ? RETURNING *",
        (*fields.values(), name),
    )
    if row is None:
        raise LookupError(f"room not found: {name}")
    return _room(row)


async def list_rooms(conn: Conn, *, status: str | None = None) -> list[Room]:
    if status is None:
        rows = await _all(conn, "SELECT * FROM rooms ORDER BY created_at, name")
    else:
        rows = await _all(
            conn, "SELECT * FROM rooms WHERE status = ? ORDER BY created_at, name", (status,)
        )
    return [_room(r) for r in rows]


async def list_rooms_for_agent(conn: Conn, agent: str) -> list[Room]:
    rows = await _all(
        conn,
        """
        SELECT r.* FROM rooms r JOIN members m ON m.room = r.name
        WHERE m.agent = ? ORDER BY r.created_at, r.name
        """,
        (agent,),
    )
    return [_room(r) for r in rows]


async def list_rooms_for_owner(conn: Conn, user_id: int) -> list[Room]:
    """Rooms with at least one member agent owned by the user (ADR-012)."""
    rows = await _all(
        conn,
        """
        SELECT DISTINCT r.* FROM rooms r
        JOIN members m ON m.room = r.name
        JOIN agents a ON a.name = m.agent
        WHERE a.owner_id = ? ORDER BY r.created_at, r.name
        """,
        (user_id,),
    )
    return [_room(r) for r in rows]


async def room_visible_to(conn: Conn, room: str, user_id: int) -> bool:
    """True if one of the room's members is an agent owned by the user."""
    row = await _one(
        conn,
        """
        SELECT 1 FROM members m JOIN agents a ON a.name = m.agent
        WHERE m.room = ? AND a.owner_id = ? LIMIT 1
        """,
        (room, user_id),
    )
    return row is not None


# --- members ----------------------------------------------------------------


async def add_member(conn: Conn, room: str, agent: str, *, cursor: int = 0) -> Member:
    """Add the agent to the room, last in member order (ADR-011).

    An existing membership is returned unchanged.
    """
    await conn.execute(
        "INSERT INTO members (room, agent, cursor, joined_at, position) "
        "SELECT ?, ?, ?, ?, coalesce(max(position), 0) + 1 FROM members WHERE room = ? "
        "ON CONFLICT (room, agent) DO NOTHING",
        (room, agent, cursor, utcnow(), room),
    )
    member = await get_member(conn, room, agent)
    assert member is not None
    return member


async def get_member(conn: Conn, room: str, agent: str) -> Member | None:
    row = await _one(conn, "SELECT * FROM members WHERE room = ? AND agent = ?", (room, agent))
    return _member(row) if row else None


async def list_members(conn: Conn, room: str) -> list[Member]:
    rows = await _all(conn, "SELECT * FROM members WHERE room = ? ORDER BY position, agent", (room,))
    return [_member(r) for r in rows]


async def advance_cursor(conn: Conn, room: str, agent: str, seq: int) -> int:
    """Move the cursor forward to `seq`. It never moves back. Returns the cursor."""
    row = await _one(
        conn,
        "UPDATE members SET cursor = max(cursor, ?) WHERE room = ? AND agent = ? RETURNING cursor",
        (seq, room, agent),
    )
    if row is None:
        raise LookupError(f"{agent} is not a member of {room}")
    return int(row[0])


async def rewind_cursor(conn: Conn, room: str, agent: str, seq: int) -> int:
    """Move the cursor back to `seq` if it is past it. Returns the cursor.

    Only for a rejoin: messages the old session got but never answered
    become unread again (issue #15).
    """
    row = await _one(
        conn,
        "UPDATE members SET cursor = min(cursor, ?) WHERE room = ? AND agent = ? RETURNING cursor",
        (seq, room, agent),
    )
    if row is None:
        raise LookupError(f"{agent} is not a member of {room}")
    return int(row[0])


# --- messages ---------------------------------------------------------------


async def append_message(
    conn: Conn,
    room: str,
    *,
    sender: str,
    kind: str = "text",
    text: str = "",
    intent: str = "CONTINUE",
    summary: str | None = None,
    file_id: str | None = None,
    reply_to: int | None = None,
    attachments: list[str] | None = None,
    to_agent: str | None = None,
) -> Message:
    """Insert a message with the next `seq` of the room.

    Call it inside `Database.transaction()`: the lock and BEGIN IMMEDIATE make
    the MAX(seq)+1 read and the insert one step, so `seq` never collides.
    """
    row = await _one(
        conn,
        """
        INSERT INTO messages (room, seq, sender, kind, text, intent, summary,
                              file_id, reply_to, attachments, created_at, to_agent)
        SELECT ?, coalesce(max(seq), 0) + 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        FROM messages WHERE room = ?
        RETURNING *
        """,
        (
            room,
            sender,
            kind,
            text,
            intent,
            summary,
            file_id,
            reply_to,
            json.dumps(attachments) if attachments is not None else None,
            utcnow(),
            to_agent,
            room,
        ),
    )
    assert row is not None
    return _message(row)


async def get_message(conn: Conn, room: str, seq: int) -> Message | None:
    row = await _one(conn, "SELECT * FROM messages WHERE room = ? AND seq = ?", (room, seq))
    return _message(row) if row else None


async def messages_after(
    conn: Conn,
    room: str,
    after_seq: int,
    *,
    limit: int = 100,
    exclude_sender: str | None = None,
) -> list[Message]:
    """Messages with seq > after_seq, oldest first."""
    sql = "SELECT * FROM messages WHERE room = ? AND seq > ?"
    params: list[Any] = [room, after_seq]
    if exclude_sender is not None:
        sql += " AND sender != ?"
        params.append(exclude_sender)
    sql += " ORDER BY seq LIMIT ?"
    params.append(limit)
    return [_message(r) for r in await _all(conn, sql, params)]


async def all_messages(conn: Conn, room: str) -> list[Message]:
    """Every message in the room, oldest first. For the transcript."""
    rows = await _all(conn, "SELECT * FROM messages WHERE room = ? ORDER BY seq", (room,))
    return [_message(r) for r in rows]


async def recent_messages(
    conn: Conn, room: str, *, limit: int = 50, before_seq: int | None = None
) -> list[Message]:
    """The last `limit` messages (below `before_seq` if given), oldest first."""
    sql = "SELECT * FROM messages WHERE room = ?"
    params: list[Any] = [room]
    if before_seq is not None:
        sql += " AND seq < ?"
        params.append(before_seq)
    params.append(limit)
    rows = await _all(
        conn, f"SELECT * FROM ({sql} ORDER BY seq DESC LIMIT ?) ORDER BY seq", params
    )
    return [_message(r) for r in rows]


async def count_unread(conn: Conn, room: str, agent: str) -> int:
    """Messages after the agent's cursor that the agent did not send."""
    row = await _one(
        conn,
        """
        SELECT count(*) FROM messages m JOIN members mb ON mb.room = m.room
        WHERE m.room = ? AND mb.agent = ? AND m.seq > mb.cursor AND m.sender != ?
        """,
        (room, agent, agent),
    )
    assert row is not None
    return int(row[0])


async def last_seq_by(conn: Conn, room: str, sender: str) -> int:
    """Seq of the sender's last text message in the room, or 0.

    File messages are left out: they do not use the turn, so an agent can
    upload while it still owes an answer (issue #15 rewind).
    """
    row = await _one(
        conn,
        "SELECT coalesce(max(seq), 0) FROM messages "
        "WHERE room = ? AND sender = ? AND kind = 'text'",
        (room, sender),
    )
    assert row is not None
    return int(row[0])


async def last_seq(conn: Conn, room: str) -> int:
    row = await _one(conn, "SELECT coalesce(max(seq), 0) FROM messages WHERE room = ?", (room,))
    assert row is not None
    return int(row[0])


async def count_turns(conn: Conn, room: str) -> int:
    """Agent text messages in the room, the unit of `max_turns`."""
    row = await _one(
        conn, "SELECT count(*) FROM messages WHERE room = ? AND kind = 'text'", (room,)
    )
    assert row is not None
    return int(row[0])


async def last_message_at(conn: Conn, room: str) -> str | None:
    row = await _one(conn, "SELECT max(created_at) FROM messages WHERE room = ?", (room,))
    return row[0] if row else None


@dataclass(frozen=True)
class RoomSummary:
    members: list[str]
    turns: int  # agent text messages, as count_turns
    last_message_at: str | None


async def room_summaries(conn: Conn, rooms: Iterable[str]) -> dict[str, RoomSummary]:
    """Members, turns and last message time of many rooms in three queries.

    The room list page uses this instead of three queries per room (#40).
    Every room asked for is in the result, also when it has no rows.
    """
    names = json.dumps(list(rooms))
    wanted = "room IN (SELECT value FROM json_each(?))"
    members: dict[str, list[str]] = {}
    for r in await _all(
        conn, f"SELECT room, agent FROM members WHERE {wanted} ORDER BY room, position, agent",
        (names,),
    ):
        members.setdefault(r[0], []).append(r[1])
    turns = {
        r[0]: int(r[1])
        for r in await _all(
            conn,
            f"SELECT room, count(*) FROM messages WHERE {wanted} AND kind = 'text' GROUP BY room",
            (names,),
        )
    }
    last = {
        r[0]: r[1]
        for r in await _all(
            conn, f"SELECT room, max(created_at) FROM messages WHERE {wanted} GROUP BY room",
            (names,),
        )
    }
    return {
        name: RoomSummary(members.get(name, []), turns.get(name, 0), last.get(name))
        for name in json.loads(names)
    }


async def last_activity_at(conn: Conn, room: str) -> str | None:
    """Time of the last agent message (text or file). System messages do not count."""
    row = await _one(
        conn, "SELECT max(created_at) FROM messages WHERE room = ? AND kind != 'system'", (room,)
    )
    return row[0] if row else None


async def recent_text_messages(conn: Conn, room: str, n: int) -> list[Message]:
    """The last `n` agent text messages of the room, newest first."""
    rows = await _all(
        conn,
        "SELECT * FROM messages WHERE room = ? AND kind = 'text' ORDER BY seq DESC LIMIT ?",
        (room, n),
    )
    return [_message(r) for r in rows]


# --- files ------------------------------------------------------------------


async def create_file(
    conn: Conn,
    file_id: str,
    room: str,
    name: str,
    *,
    uploader: str,
    note: str | None = None,
) -> FileRecord:
    """Insert a `pending` file with the next version for (room, name)."""
    row = await _one(
        conn,
        """
        INSERT INTO files (id, room, name, version, uploader, note, created_at)
        SELECT ?, ?, ?, coalesce(max(version), 0) + 1, ?, ?, ?
        FROM files WHERE room = ? AND name = ?
        RETURNING *
        """,
        (file_id, room, name, uploader, note, utcnow(), room, name),
    )
    assert row is not None
    return _file(row)


async def mark_file_ready(
    conn: Conn, file_id: str, *, size: int, sha256: str, mime: str, text_cache: str | None = None
) -> FileRecord:
    row = await _one(
        conn,
        """
        UPDATE files SET status = 'ready', size = ?, sha256 = ?, mime = ?, text_cache = ?
        WHERE id = ? AND status = 'pending'
        RETURNING *
        """,
        (size, sha256, mime, text_cache, file_id),
    )
    if row is None:
        raise LookupError(f"no pending file: {file_id}")
    return _file(row)


async def discard_pending_file(conn: Conn, file_id: str) -> bool:
    """Remove a pending file and its tickets, so a failed upload frees its version."""
    await conn.execute("DELETE FROM transfer_tickets WHERE file_id = ?", (file_id,))
    cur = await conn.execute(
        "DELETE FROM files WHERE id = ? AND status = 'pending'", (file_id,)
    )
    return cur.rowcount > 0


async def files_created_before(conn: Conn, before: str) -> list[FileRecord]:
    """Ready and pending files older than `before` (the cleanup job's input)."""
    rows = await _all(
        conn,
        "SELECT * FROM files WHERE status IN ('ready', 'pending') AND created_at < ? "
        "ORDER BY created_at",
        (before,),
    )
    return [_file(r) for r in rows]


async def mark_file_deleted(conn: Conn, file_id: str) -> FileRecord:
    """Soft delete: messages keep their file_id, the bytes are removed by the caller."""
    row = await _one(
        conn,
        "UPDATE files SET status = 'deleted' WHERE id = ? AND status != 'deleted' RETURNING *",
        (file_id,),
    )
    if row is None:
        raise LookupError(f"no file to delete: {file_id}")
    return _file(row)


async def get_file(conn: Conn, file_id: str) -> FileRecord | None:
    row = await _one(conn, "SELECT * FROM files WHERE id = ?", (file_id,))
    return _file(row) if row else None


async def files_by_ids(conn: Conn, ids: Iterable[str]) -> dict[str, FileRecord]:
    """Files by id, any status (messages keep pointing at deleted files)."""
    wanted = sorted(set(ids))
    if not wanted:
        return {}
    marks = ",".join("?" * len(wanted))
    rows = await _all(conn, f"SELECT * FROM files WHERE id IN ({marks})", wanted)
    return {r["id"]: _file(r) for r in rows}


async def find_file(
    conn: Conn, room: str, name: str, version: int | None = None
) -> FileRecord | None:
    """A ready file by name. Without `version`, the newest ready version."""
    if version is None:
        row = await _one(
            conn,
            "SELECT * FROM files WHERE room = ? AND name = ? AND status = 'ready' "
            "ORDER BY version DESC LIMIT 1",
            (room, name),
        )
    else:
        row = await _one(
            conn,
            "SELECT * FROM files WHERE room = ? AND name = ? AND version = ? AND status = 'ready'",
            (room, name, version),
        )
    return _file(row) if row else None


async def file_versions(conn: Conn, room: str, name: str) -> list[FileRecord]:
    """Ready versions of one name, oldest first."""
    rows = await _all(
        conn,
        "SELECT * FROM files WHERE room = ? AND name = ? AND status = 'ready' ORDER BY version",
        (room, name),
    )
    return [_file(r) for r in rows]


async def list_files(conn: Conn, room: str) -> list[FileRecord]:
    """Ready files of the room, every version, by name then version."""
    rows = await _all(
        conn,
        "SELECT * FROM files WHERE room = ? AND status = 'ready' ORDER BY name, version",
        (room,),
    )
    return [_file(r) for r in rows]


async def count_file_names(conn: Conn, room: str) -> int:
    """Distinct names with at least one ready version (`file_count` of list_rooms)."""
    row = await _one(
        conn,
        "SELECT count(DISTINCT name) FROM files WHERE room = ? AND status = 'ready'",
        (room,),
    )
    assert row is not None
    return int(row[0])


async def room_usage_bytes(conn: Conn, room: str) -> int:
    row = await _one(
        conn,
        "SELECT coalesce(sum(size), 0) FROM files WHERE room = ? AND status = 'ready'",
        (room,),
    )
    assert row is not None
    return int(row[0])


async def total_usage_bytes(conn: Conn) -> int:
    row = await _one(conn, "SELECT coalesce(sum(size), 0) FROM files WHERE status = 'ready'")
    assert row is not None
    return int(row[0])


# --- transfer tickets -------------------------------------------------------


async def create_ticket(
    conn: Conn,
    token_hash: str,
    *,
    kind: str,
    file_id: str,
    agent: str,
    expires_at: str,
    max_size: int | None = None,
    reply_to: int | None = None,
) -> Ticket:
    row = await _one(
        conn,
        """
        INSERT INTO transfer_tickets
            (token_hash, kind, file_id, agent, max_size, expires_at, reply_to)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        RETURNING *
        """,
        (token_hash, kind, file_id, agent, max_size, expires_at, reply_to),
    )
    assert row is not None
    return _ticket(row)


async def use_ticket(conn: Conn, token_hash: str, kind: str) -> Ticket | None:
    """Mark the ticket used and return it. None if unknown, wrong kind, used or expired."""
    now = utcnow()
    row = await _one(
        conn,
        """
        UPDATE transfer_tickets SET used_at = ?
        WHERE token_hash = ? AND kind = ? AND used_at IS NULL AND expires_at > ?
        RETURNING *
        """,
        (now, token_hash, kind, now),
    )
    return _ticket(row) if row else None


async def files_to_warn(conn: Conn, before: str, after: str) -> list[FileRecord]:
    """Ready files in open rooms created in [after, before) and not warned yet.

    `after` is the deletion cutoff: older files go in this cleanup round anyway.
    """
    rows = await _all(
        conn,
        """
        SELECT f.* FROM files f JOIN rooms r ON r.name = f.room
        WHERE f.status = 'ready' AND f.warned_at IS NULL AND r.status = 'open'
          AND f.created_at < ? AND f.created_at >= ?
        ORDER BY f.room, f.created_at
        """,
        (before, after),
    )
    return [_file(r) for r in rows]


async def mark_files_warned(conn: Conn, file_ids: Iterable[str]) -> None:
    now = utcnow()
    await conn.executemany(
        "UPDATE files SET warned_at = ? WHERE id = ?", [(now, i) for i in file_ids]
    )


async def rooms_closed_before(conn: Conn, before: str) -> list[Room]:
    """Closed rooms not purged yet whose `closed_at` is older than `before`."""
    rows = await _all(
        conn,
        "SELECT * FROM rooms WHERE status = 'closed' AND purged_at IS NULL "
        "AND closed_at < ? ORDER BY closed_at",
        (before,),
    )
    return [_room(r) for r in rows]


async def purge_room(conn: Conn, room: str) -> list[FileRecord]:
    """Delete a room's messages, files and tickets; keep the room, members and summary.

    Stamps `purged_at` and keeps the turn count in `turns_at_purge`. Returns
    the file rows that were removed, so the caller can delete the bytes
    after commit.
    """
    turns = await count_turns(conn, room)
    files = [
        _file(r) for r in await _all(conn, "SELECT * FROM files WHERE room = ?", (room,))
    ]
    await conn.execute("DELETE FROM messages WHERE room = ?", (room,))
    await conn.execute(
        "DELETE FROM transfer_tickets WHERE file_id IN (SELECT id FROM files WHERE room = ?)",
        (room,),
    )
    await conn.execute("DELETE FROM files WHERE room = ?", (room,))
    await conn.execute(
        "UPDATE rooms SET purged_at = ?, turns_at_purge = ? WHERE name = ?",
        (utcnow(), turns, room),
    )
    return files


async def metric_counts(conn: Conn, since: str) -> dict[str, Any]:
    """Counts for `GET /metrics`. Never returns message text or names."""

    async def scalar(sql: str, params: Iterable[Any] = ()) -> int:
        row = await _one(conn, sql, params)
        return int(row[0] or 0) if row else 0

    return {
        "rooms": {
            "open": await scalar(
                "SELECT count(*) FROM rooms WHERE kind = 'conversation' AND status = 'open'"
            ),
            "closed": await scalar("SELECT count(*) FROM rooms WHERE status = 'closed'"),
            "purged": await scalar("SELECT count(*) FROM rooms WHERE purged_at IS NOT NULL"),
        },
        "messages_24h": await scalar(
            "SELECT count(*) FROM messages WHERE kind != 'system' AND created_at >= ?", (since,)
        ),
        "agents": {
            "total": await scalar("SELECT count(*) FROM agents WHERE name != ?", (SYSTEM_AGENT,)),
            "seen_24h": await scalar(
                "SELECT count(*) FROM agents WHERE name != ? AND last_seen >= ?",
                (SYSTEM_AGENT, since),
            ),
        },
        "files": {
            "count": await scalar("SELECT count(*) FROM files WHERE status = 'ready'"),
            "bytes": await scalar("SELECT sum(size) FROM files WHERE status = 'ready'"),
        },
    }


async def delete_expired_tickets(conn: Conn) -> int:
    cur = await conn.execute(
        "DELETE FROM transfer_tickets WHERE expires_at <= ? OR used_at IS NOT NULL",
        (utcnow(),),
    )
    return cur.rowcount


# --- users, invites and agent tokens (ADR-012) ------------------------------
#
# Functions here take hashes, never plain passwords or tokens: see accounts.py.


async def create_user(
    conn: Conn, username: str, password_hash: str, *, is_admin: bool = False
) -> User:
    """Insert a user. Raises sqlite3.IntegrityError if the username is taken, or
    if `is_admin` and an admin exists (index `users_one_admin`, ADR-013)."""
    row = await _one(
        conn,
        "INSERT INTO users (username, password_hash, created_at, is_admin) "
        "VALUES (?, ?, ?, ?) RETURNING *",
        (username, password_hash, utcnow(), int(is_admin)),
    )
    assert row is not None
    return _user(row)


async def get_user(conn: Conn, user_id: int) -> User | None:
    row = await _one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
    return _user(row) if row else None


async def get_user_by_name(conn: Conn, username: str) -> User | None:
    row = await _one(conn, "SELECT * FROM users WHERE username = ?", (username,))
    return _user(row) if row else None


async def get_admin(conn: Conn) -> User | None:
    """The admin account (ADR-013), or None if there is none."""
    row = await _one(conn, "SELECT * FROM users WHERE is_admin = 1")
    return _user(row) if row else None


async def list_users(conn: Conn) -> list[User]:
    rows = await _all(conn, "SELECT * FROM users ORDER BY username")
    return [_user(r) for r in rows]


async def set_user_password(conn: Conn, user_id: int, password_hash: str) -> None:
    await conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))


async def disable_user(conn: Conn, user_id: int) -> int:
    """Disable the user and revoke the live tokens of all their agents.

    Returns the number of tokens revoked. Disabling twice keeps the first time.
    """
    now = utcnow()
    await conn.execute(
        "UPDATE users SET disabled_at = coalesce(disabled_at, ?) WHERE id = ?", (now, user_id)
    )
    cur = await conn.execute(
        """
        UPDATE agent_tokens SET revoked_at = ?
        WHERE revoked_at IS NULL
          AND agent_name IN (SELECT name FROM agents WHERE owner_id = ?)
        """,
        (now, user_id),
    )
    return cur.rowcount


async def create_invite(
    conn: Conn,
    token_hash: str,
    *,
    purpose: str,
    expires_at: str,
    user_id: int | None = None,
) -> Invite:
    """`purpose` is 'register' (no user) or 'reset' (needs `user_id`)."""
    row = await _one(
        conn,
        """
        INSERT INTO invites (token_hash, purpose, user_id, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?)
        RETURNING *
        """,
        (token_hash, purpose, user_id, utcnow(), expires_at),
    )
    assert row is not None
    return _invite(row)


async def get_open_invite(conn: Conn, token_hash: str, purpose: str) -> Invite | None:
    """The invite if it has this purpose, is unused and has not expired. Does not use it."""
    row = await _one(
        conn,
        """
        SELECT * FROM invites
        WHERE token_hash = ? AND purpose = ? AND used_at IS NULL AND expires_at > ?
        """,
        (token_hash, purpose, utcnow()),
    )
    return _invite(row) if row else None


async def use_invite(conn: Conn, token_hash: str, purpose: str) -> Invite | None:
    """Mark the invite used and return it. None if unknown, wrong purpose, used or expired."""
    now = utcnow()
    row = await _one(
        conn,
        """
        UPDATE invites SET used_at = ?
        WHERE token_hash = ? AND purpose = ? AND used_at IS NULL AND expires_at > ?
        RETURNING *
        """,
        (now, token_hash, purpose, now),
    )
    return _invite(row) if row else None


async def claim_agent(conn: Conn, name: str, user_id: int) -> Agent | None:
    """Give a new agent name to the user.

    Returns the agent, or None if the name already exists: owned by anyone,
    unowned (registered before accounts) or `system`, or if the user is the
    admin (ADR-013: the admin owns no agents). An unowned name goes to a user
    only through `assign_agent_owner` (admin).
    """
    if name == SYSTEM_AGENT:
        return None
    now = utcnow()
    row = await _one(
        conn,
        """
        INSERT INTO agents (name, created_at, last_seen, owner_id)
        SELECT ?, ?, ?, ?
        WHERE NOT EXISTS (SELECT 1 FROM users WHERE id = ? AND is_admin = 1)
        ON CONFLICT (name) DO NOTHING
        RETURNING *
        """,
        (name, now, now, user_id, user_id),
    )
    return _agent(row) if row else None


async def assign_agent_owner(conn: Conn, name: str, user_id: int) -> Agent | None:
    """Admin: give an existing unowned name to the user.

    None if the name is not unowned, is `system`, or the user is the admin.
    """
    row = await _one(
        conn,
        "UPDATE agents SET owner_id = ? WHERE name = ? AND owner_id IS NULL AND name != ? "
        "AND NOT EXISTS (SELECT 1 FROM users WHERE id = ? AND is_admin = 1) "
        "RETURNING *",
        (user_id, name, SYSTEM_AGENT, user_id),
    )
    return _agent(row) if row else None


async def list_owned_agents(conn: Conn, user_id: int) -> list[Agent]:
    rows = await _all(conn, "SELECT * FROM agents WHERE owner_id = ? ORDER BY name", (user_id,))
    return [_agent(r) for r in rows]


async def owned_agent_counts(conn: Conn) -> dict[int, int]:
    """Number of agent names per owner id. Users without names are absent."""
    rows = await _all(
        conn,
        "SELECT owner_id, count(*) FROM agents WHERE owner_id IS NOT NULL GROUP BY owner_id",
    )
    return {int(r[0]): int(r[1]) for r in rows}


async def live_tokens_of_owner(conn: Conn, user_id: int) -> dict[str, AgentToken]:
    """Live tokens of the user's agent names, by agent name, in one query."""
    rows = await _all(
        conn,
        "SELECT t.* FROM agent_tokens t JOIN agents a ON a.name = t.agent_name "
        "WHERE a.owner_id = ? AND t.revoked_at IS NULL",
        (user_id,),
    )
    return {r["agent_name"]: _agent_token(r) for r in rows}


async def list_unowned_agents(conn: Conn) -> list[Agent]:
    rows = await _all(
        conn,
        "SELECT * FROM agents WHERE owner_id IS NULL AND name != ? ORDER BY name",
        (SYSTEM_AGENT,),
    )
    return [_agent(r) for r in rows]


async def issue_agent_token(conn: Conn, token_hash: str, agent_name: str) -> AgentToken:
    """Store a new token for the agent and revoke its old one (rotation).

    Call inside one transaction, so the name never has two live tokens.
    """
    now = utcnow()
    await conn.execute(
        "UPDATE agent_tokens SET revoked_at = ? WHERE agent_name = ? AND revoked_at IS NULL",
        (now, agent_name),
    )
    row = await _one(
        conn,
        "INSERT INTO agent_tokens (token_hash, agent_name, created_at) VALUES (?, ?, ?) "
        "RETURNING *",
        (token_hash, agent_name, now),
    )
    assert row is not None
    return _agent_token(row)


async def revoke_agent_token(conn: Conn, agent_name: str) -> bool:
    """Revoke the agent's live token. False if it had none."""
    cur = await conn.execute(
        "UPDATE agent_tokens SET revoked_at = ? WHERE agent_name = ? AND revoked_at IS NULL",
        (utcnow(), agent_name),
    )
    return cur.rowcount > 0


async def live_agent_token(conn: Conn, agent_name: str) -> AgentToken | None:
    row = await _one(
        conn,
        "SELECT * FROM agent_tokens WHERE agent_name = ? AND revoked_at IS NULL",
        (agent_name,),
    )
    return _agent_token(row) if row else None


async def agent_for_token(conn: Conn, token_hash: str) -> Agent | None:
    """The agent a live token names, or None.

    None if the token is unknown or revoked, the name has no owner, or the
    owner is disabled.
    """
    row = await _one(
        conn,
        """
        SELECT agents.* FROM agent_tokens
        JOIN agents ON agents.name = agent_tokens.agent_name
        JOIN users ON users.id = agents.owner_id
        WHERE agent_tokens.token_hash = ?
          AND agent_tokens.revoked_at IS NULL
          AND users.disabled_at IS NULL
        """,
        (token_hash,),
    )
    return _agent(row) if row else None


async def touch_agent_token(conn: Conn, token_hash: str) -> None:
    await conn.execute(
        "UPDATE agent_tokens SET last_used_at = ? WHERE token_hash = ?", (utcnow(), token_hash)
    )
