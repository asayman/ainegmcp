"""Service layer: messaging and room rules on top of db.py and hub.py.

Every public method takes the caller's MCP `session_id`. The service maps it to
the agent name (docs/architecture/identity.md) and raises `NOT_JOINED` when the
session has no name. The MCP layer (task 7) only translates arguments and
`ServiceError` into tool results.

Room access (ADR-009): every method that takes a room checks membership before
it reads anything, and returns `NOT_MEMBER` without content otherwise.

Conversation protocol (task 6): the rules live in protocol.py. This module
loads the room state, calls them and writes the result in one transaction.
Timeouts are applied in two ways: lazily, in a short transaction before each
room tool reads the room (`_settle`), and by `sweep()`, which the app runs
every few seconds (`run_sweeper`) so a waiting agent wakes on time and a room
nobody touches still closes.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
import re
import secrets
import shutil
import time
from collections import Counter, deque
from collections.abc import AsyncIterable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from ulid import ULID

from ainegmcp import accounts, db, protocol
from ainegmcp.config import Settings
from ainegmcp.db import Conn, Database
from ainegmcp.errors import ServiceError
from ainegmcp.files import (
    FileStore,
    check_filename,
    detect_mime,
    detect_mime_file,
    is_text_mime,
    pdf_text,
    sha256_hex,
)
from ainegmcp.hub import Hub
from ainegmcp.protocol import INTENTS, ProtocolSettings

__all__ = ["LOBBY", "Limits", "Service", "ServiceError", "invite_channel"]

log = logging.getLogger(__name__)

LOBBY = "lobby"
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
# Refused at registration (ADR-013). Usernames only, not agent names.
RESERVED_USERNAMES = frozenset(
    {"admin", "administrator", "superuser", "superadmin", "root", "sysadmin"}
)

MAX_TEXT_BYTES = 16 * 1024
MAX_SUMMARY_BYTES = 8 * 1024
MAX_ABOUT_CHARS = 280
MAX_NOTE_CHARS = 280
MAX_INLINE_FILE_BYTES = 256 * 1024
MAX_ATTACHMENTS = 10  # file names on one message
MAX_READ_CHARS = 64 * 1024  # one read_file page
DOWNLOAD_DIR = "ainegmcp_gelen"  # local folder in the download command, under ~
MIN_MAX_TURNS, MAX_MAX_TURNS = 2, 200
MAX_ROOM_MEMBERS = 3  # Phase 2 limit, creator included (ADR-011)
WAIT_LIMIT_DEFAULT, WAIT_LIMIT_MAX = 20, 50
HISTORY_LIMIT_DEFAULT, HISTORY_LIMIT_MAX = 50, 100

MIN_PASSWORD_CHARS = 12  # ADR-012
MAX_PASSWORD_CHARS = 1024  # scrypt input stays small
LINK_TTL_DAYS = 7  # invite and reset links
MAX_AGENTS_PER_USER = 10  # ADR-012
# Checked when the username is unknown or disabled, so a failed login costs
# the same scrypt time either way (no username probing by timing).
_DUMMY_PASSWORD_HASH = accounts.hash_password(secrets.token_urlsafe(16))
UPLOAD_FLUSH_BYTES = 1 << 20  # receive_upload writes the body in batches of about 1 MiB
TOKEN_TOUCH_S = 60  # agent_tokens.last_used_at is written at most this often per token
NAME_HOLD_S = 120  # a name bound to a session stays taken this long after last_seen
ONLINE_S = 60  # list_agents reports `online` within this window
RATE_WINDOW_S = 60.0
SWEEP_INTERVAL_S = 5.0
DISK_CHECK_INTERVAL_S = 60.0
DISK_WARNING_POINTS = 10  # warn this many percentage points below the disk limit
HEALTH_DB_TIMEOUT_S = 2.0
CLEANUP_INTERVAL_S = 3600.0  # the file cleanup job runs this often inside the sweeper
RETENTION_WARNING = timedelta(hours=24)  # files are announced this long before deletion


def invite_channel(agent: str) -> str:
    """Hub key that wakes an agent when it is invited to a new room.

    `@` never appears in a room name (NAME_RE), so keys cannot collide.
    """
    return f"@{agent}"


@dataclass(frozen=True, slots=True)
class Limits:
    default_max_turns: int = 50
    rate_per_min: int = 20
    wait_max_s: int = 60
    max_file_bytes: int = 20 * 1024 * 1024
    ticket_ttl_s: int = 600
    room_quota_bytes: int = 1024 * 1024 * 1024
    total_quota_bytes: int = 20 * 1024**3
    disk_max_used: float = 0.80  # share of the disk that may be in use after an upload
    upload_per_min: int = 10
    file_ttl_days: int = 0  # 0: files are never deleted by the cleanup job (OQ-006)
    closed_room_ttl_days: int = 0  # 0: closed rooms keep their messages and files
    protocol: ProtocolSettings = ProtocolSettings()

    @classmethod
    def from_settings(cls, settings: Settings) -> Limits:
        return cls(
            default_max_turns=settings.default_max_turns,
            rate_per_min=settings.rate_per_min,
            wait_max_s=settings.wait_max_s,
            max_file_bytes=settings.max_file_mb * 1024 * 1024,
            ticket_ttl_s=settings.ticket_ttl_s,
            room_quota_bytes=settings.room_quota_mb * 1024 * 1024,
            total_quota_bytes=settings.total_quota_gb * 1024**3,
            disk_max_used=settings.disk_max_used_percent / 100,
            upload_per_min=settings.upload_per_min,
            file_ttl_days=settings.file_ttl_days,
            closed_room_ttl_days=settings.closed_room_ttl_days,
            protocol=ProtocolSettings(
                turn_timeout_s=settings.turn_timeout_s,
                idle_timeout_s=settings.idle_timeout_s,
                max_rejected_proposals=settings.max_rejected_proposals,
                polite_hint=settings.polite_hint,
                max_turns_warning=settings.max_turns_warning,
            ),
        )


class RateLimiter:
    """Sliding one-minute window per key, in memory (one process, ADR-003).

    A key with no hit inside the window is dropped, so keys that are never
    used again (for example random usernames on a failed login) do not stay
    in memory: at most once per window, `record` sweeps all keys.
    """

    def __init__(self, per_min: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._per_min = per_min
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._last_sweep = clock()

    def retry_after(self, key: str) -> int | None:
        """Seconds to wait before the next hit is allowed, or None if allowed now."""
        hits = self._prune(key)
        if len(hits) < self._per_min:
            return None
        return max(1, math.ceil(RATE_WINDOW_S - (self._clock() - hits[0])))

    def record(self, key: str) -> None:
        now = self._clock()
        if now - self._last_sweep >= RATE_WINDOW_S:
            self._last_sweep = now
            for k in list(self._hits):
                self._prune(k)
        self._prune(key)
        self._hits.setdefault(key, deque()).append(now)

    def __len__(self) -> int:
        """Number of keys held in memory."""
        return len(self._hits)

    def _prune(self, key: str) -> deque[float]:
        hits = self._hits.get(key)
        if hits is None:
            return deque()
        cutoff = self._clock() - RATE_WINDOW_S
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if not hits:
            del self._hits[key]
        return hits


def _write_chunks(out: BinaryIO, hasher: Any, chunks: list[bytes]) -> None:
    """Hash and write one batch of upload chunks (runs in a worker thread)."""
    for chunk in chunks:
        hasher.update(chunk)
        out.write(chunk)


def _unlink_all(paths: list[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


def _age_s(timestamp: str) -> float:
    then = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    return (datetime.now(UTC) - then).total_seconds()


DiskUsage = Callable[[Path], tuple[int, int]]  # (total, used) bytes of the disk


def _disk_usage(path: Path) -> tuple[int, int]:
    """Total and used bytes of the disk that holds `path` (or its nearest parent)."""
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    usage = shutil.disk_usage(path)
    return usage.total, usage.used


def _clamp(value: int | None, default: int, low: int, high: int) -> int:
    if value is None:
        return default
    return max(low, min(high, int(value)))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _size_mismatch(expected: int, got: int) -> ServiceError:
    return ServiceError(
        "SIZE_MISMATCH",
        f"The body has {got} bytes or more, request_upload said {expected}.",
        expected=expected,
    )


def _file_ref(f: db.FileRecord | None) -> dict[str, Any] | None:
    if f is None:
        return None
    out: dict[str, Any] = {"name": f.name, "version": f.version, "size": f.size}
    if f.status == "deleted":
        out["deleted"] = True
    return out


def _message_dict(
    m: db.Message, files: Mapping[str, db.FileRecord] | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "room": m.room,
        "seq": m.seq,
        "kind": m.kind,
        "sender": m.sender,
        "text": m.text,
        "reply_to": m.reply_to,
        "created_at": m.created_at,
    }
    if m.to_agent is not None:
        out["to"] = m.to_agent
    if m.kind == "text":
        out["intent"] = m.intent
        if m.summary is not None:
            out["summary"] = m.summary
    if m.attachments:
        found = files or {}
        out["attachments"] = [_file_ref(found.get(i)) or {"id": i} for i in m.attachments]
    if m.file_id is not None:
        out["file"] = _file_ref((files or {}).get(m.file_id)) or {"id": m.file_id}
    return out


async def _message_files(c: Conn, msgs: list[db.Message]) -> dict[str, db.FileRecord]:
    """Files the messages point at: file messages and attachments."""
    ids = [m.file_id for m in msgs if m.file_id is not None]
    ids += [i for m in msgs for i in m.attachments or ()]
    return await db.files_by_ids(c, ids)


async def _messages_out(c: Conn, msgs: list[db.Message]) -> list[dict[str, Any]]:
    """Message dicts with files and attachments resolved to name, version and size."""
    files = await _message_files(c, msgs)
    return [_message_dict(m, files) for m in msgs]


class Service:
    def __init__(
        self,
        database: Database,
        hub: Hub,
        limits: Limits | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        files: FileStore | None = None,
        public_url: str = "http://localhost:8000",
        disk_usage: DiskUsage = _disk_usage,
    ) -> None:
        self.db = database
        self.hub = hub
        self.files = files
        self.public_url = public_url.rstrip("/")
        self.limits = limits or Limits()
        self._rate = RateLimiter(self.limits.rate_per_min, clock)
        self._uploads = RateLimiter(self.limits.upload_per_min, clock)
        self._disk_usage = disk_usage
        self._clock = clock
        self._last_cleanup: float | None = None
        self._last_disk_check: float | None = None
        self._disk_warned = False  # set while usage stays at or above the warning level
        self.last_cleanup_at: str | None = None  # UTC time of the last finished cleanup
        self._waiting: Counter[str] = Counter()
        self._token_touched: dict[str, float] = {}  # token hash -> monotonic time

    async def start(self) -> None:
        """Create the lobby if it does not exist yet, and the file folder
        (`/healthz` checks that it exists)."""
        if self.files is not None:
            await asyncio.to_thread(self.files.root.mkdir, parents=True, exist_ok=True)
        async with self.db.transaction() as c:
            if await db.get_room(c, LOBBY) is None:
                await db.create_room(
                    c,
                    LOBBY,
                    kind="lobby",
                    turn_policy="free",
                    created_by=db.SYSTEM_AGENT,
                    topic="Open to every agent. Do not put topic details here.",
                )

    # --- helpers ------------------------------------------------------------

    async def _current(self, c: Conn, session_id: str) -> db.Agent:
        agent = await db.get_agent_by_session(c, session_id)
        if agent is None:
            raise ServiceError("NOT_JOINED", "Call join first.")
        await db.touch_agent(c, agent.name)
        return agent

    async def _member_room(self, c: Conn, room: str, agent: str) -> db.Room:
        found = await db.get_room(c, room)
        if found is None:
            raise ServiceError("ROOM_NOT_FOUND", f"No room named {room!r}.")
        if await db.get_member(c, room, agent) is None:
            raise ServiceError("NOT_MEMBER", f"You are not a member of {room!r}.")
        return found

    @staticmethod
    async def _proposal(c: Conn, room: db.Room) -> db.Message | None:
        if room.open_proposal_seq is None:
            return None
        return await db.get_message(c, room.name, room.open_proposal_seq)

    async def _apply(self, c: Conn, room: db.Room, t: protocol.Transition) -> db.Room:
        updated = await db.update_room(c, room.name, **t.fields)
        if t.notice:
            await db.append_message(
                c, room.name, sender=db.SYSTEM_AGENT, kind="system", text=t.notice
            )
        return updated

    async def _settle_rooms(self, c: Conn, rooms: list[db.Room]) -> list[str]:
        """Apply every due timeout to the rooms. Returns the names that changed."""
        changed = []
        now = datetime.now(UTC)
        for room in rooms:
            members = [m.agent for m in await db.list_members(c, room.name)]
            for _ in range(3):  # a turn pass can be followed by an idle close
                t = protocol.due_event(
                    room,
                    now=now,
                    last_activity=await db.last_activity_at(c, room.name),
                    turns=await db.count_turns(c, room.name),
                    members=members,
                    proposal=await self._proposal(c, room),
                    settings=self.limits.protocol,
                    stamp=db.utcnow(),
                )
                if t is None:
                    break
                room = await self._apply(c, room, t)
                if room.name not in changed:
                    changed.append(room.name)
        return changed

    async def _settle(self, session_id: str, room: str | None) -> None:
        """Apply due timeouts before a tool reads a room (or all rooms of the agent).

        Runs in its own transaction: an error raised later by the tool rolls
        back only the tool's own transaction, not the timeout.
        """
        async with self.db.transaction() as c:
            agent = await db.get_agent_by_session(c, session_id)
            if agent is None:
                return
            if room is None:
                rooms = await db.list_rooms_for_agent(c, agent.name)
            else:
                found = await db.get_room(c, room)
                if found is None or await db.get_member(c, room, agent.name) is None:
                    return
                rooms = [found]
            changed = await self._settle_rooms(c, [r for r in rooms if r.status == "open"])
        for name in changed:
            await self.hub.notify(name)

    async def sweep(self) -> list[str]:
        """Apply due timeouts to every open room. Returns the names that changed."""
        async with self.db.transaction() as c:
            changed = await self._settle_rooms(c, await db.list_rooms(c, status="open"))
        for name in changed:
            await self.hub.notify(name)
        return changed

    async def cleanup(self) -> dict[str, int]:
        """The retention job (file-sharing.md, Saklama; OQ-006).

        Always: drop expired and used tickets (hashes only, no user data).
        With `file_ttl_days` > 0: ready files older than that are soft
        deleted (bytes removed, messages keep the name), and pending files
        older than that, whose upload never came, are removed. Ready files in
        open rooms that go within the next 24 hours get one system warning
        per room. With `closed_room_ttl_days` > 0: closed rooms older than
        that lose their messages and files; the room, members and summary
        stay. 0 turns each part off. Returns the counts.
        """
        ttl = self.limits.file_ttl_days
        room_ttl = self.limits.closed_room_ttl_days
        now = datetime.now(UTC)
        expired: list[db.FileRecord] = []
        purged: list[str] = []
        warned: dict[str, list[db.FileRecord]] = {}
        pending = 0
        async with self.db.transaction() as c:
            if room_ttl > 0:
                cutoff = db.stamp(now - timedelta(days=room_ttl))
                for room in await db.rooms_closed_before(c, cutoff):
                    await db.purge_room(c, room.name)
                    purged.append(room.name)
            if ttl > 0:
                cutoff = db.stamp(now - timedelta(days=ttl))
                for f in await db.files_created_before(c, cutoff):
                    if f.status == "pending":
                        pending += await db.discard_pending_file(c, f.id)
                    else:
                        await db.mark_file_deleted(c, f.id)
                        expired.append(f)
                soon = db.stamp(now - timedelta(days=ttl) + RETENTION_WARNING)
                for f in await db.files_to_warn(c, soon, cutoff):
                    warned.setdefault(f.room, []).append(f)
                for room_name, files in warned.items():
                    names = ", ".join(f"{f.name} (v{f.version})" for f in files)
                    await db.append_message(
                        c, room_name, sender=db.SYSTEM_AGENT, kind="system",
                        text=(
                            f"Retention: these files are deleted from the server in about "
                            f"24 hours ({ttl} days after upload): {names}. "
                            "Download the ones you need."
                        ),
                    )
                    await db.mark_files_warned(c, [f.id for f in files])
            tickets = await db.delete_expired_tickets(c)
        self.last_cleanup_at = db.utcnow()
        if self.files is not None:  # after commit, like delete_file
            for f in expired:
                await asyncio.to_thread(self.files.delete, f.room, f.id)
            for name in purged:
                await asyncio.to_thread(self.files.delete_room, name)
        for name in warned:
            await self.hub.notify(name)
        if expired:
            log.info("cleanup: %d files older than %d days deleted", len(expired), ttl)
        if purged:
            log.info("cleanup: %d rooms closed over %d days ago purged", len(purged), room_ttl)
        return {
            "files": len(expired),
            "pending": pending,
            "tickets": tickets,
            "rooms": len(purged),
            "warned": sum(len(v) for v in warned.values()),
        }

    async def metrics(self) -> dict[str, Any]:
        """Server counts for `GET /metrics` (admin only). No message text, no names."""
        since = db.stamp(datetime.now(UTC) - timedelta(hours=24))
        async with self.db.read() as c:
            out = await db.metric_counts(c, since)
            agents = await db.list_agents(c)
        out["agents"]["online"] = sum(1 for a in agents if self._online(a))
        disk: dict[str, Any] | None = None
        if self.files is not None:
            total, used = await asyncio.to_thread(self._disk_usage, self.files.root)
            disk = {
                "total_bytes": total,
                "used_bytes": used,
                "used_percent": round(100 * used / total, 1) if total else None,
                "max_used_percent": round(100 * self.limits.disk_max_used),
            }
        out["disk"] = disk
        out["last_cleanup_at"] = self.last_cleanup_at
        out["generated_at"] = db.utcnow()
        return out

    async def check_disk(self) -> bool:
        """Log one warning when disk use comes within `DISK_WARNING_POINTS` of the limit.

        The limit is `disk_max_used` (AINEG_DISK_MAX_USED_PERCENT), where uploads
        stop with QUOTA_EXCEEDED. The warning is written once per crossing: it
        comes again only after use went below the warning level. Returns True
        while use is at or above it.
        """
        if self.files is None:
            return False
        total, used = await asyncio.to_thread(self._disk_usage, self.files.root)
        if total <= 0:
            return False
        percent = 100 * used / total
        limit = round(100 * self.limits.disk_max_used)
        warn_at = max(0, limit - DISK_WARNING_POINTS)
        high = percent >= warn_at
        if high and not self._disk_warned:
            log.warning(
                "disk %.1f%% used: uploads stop at %d%% (AINEG_DISK_MAX_USED_PERCENT)",
                percent, limit,
            )
        self._disk_warned = high
        return high

    async def health(self) -> list[str]:
        """Names of failed checks for `/healthz`: `db` (a query answers in
        time) and `files` (the file folder exists and is writable). Empty: ok."""
        failed: list[str] = []

        async def ping() -> None:
            async with self.db.read() as c:
                await (await c.execute("SELECT 1")).fetchone()

        try:
            await asyncio.wait_for(ping(), HEALTH_DB_TIMEOUT_S)
        except Exception:
            log.exception("health: database check failed")
            failed.append("db")
        if self.files is not None:
            root = self.files.root
            ok = await asyncio.to_thread(lambda: root.is_dir() and os.access(root, os.W_OK))
            if not ok:
                log.error("health: file folder is missing or not writable")
                failed.append("files")
        return failed

    async def run_sweeper(self, interval_s: float = SWEEP_INTERVAL_S) -> None:
        """Call `sweep()` forever, `check_disk()` once a minute, and `cleanup()`
        once an hour (both first at start).

        The app starts it as a task and cancels it on exit.
        """
        while True:
            try:
                await self.sweep()
            except Exception:  # keep sweeping; one bad round must not stop timeouts
                log.exception("sweep failed")
            now = self._clock()
            if (
                self._last_disk_check is None
                or now - self._last_disk_check >= DISK_CHECK_INTERVAL_S
            ):
                self._last_disk_check = now
                try:
                    await self.check_disk()
                except Exception:
                    log.exception("disk check failed")
            if self._last_cleanup is None or now - self._last_cleanup >= CLEANUP_INTERVAL_S:
                self._last_cleanup = now
                try:
                    await self.cleanup()
                except Exception:
                    log.exception("file cleanup failed")
            await asyncio.sleep(interval_s)

    @staticmethod
    def _your_turn(room: db.Room, agent: str) -> bool:
        if room.status != "open":
            return False
        return room.turn_policy == "free" or room.turn_holder == agent

    async def _room_state(self, c: Conn, room: db.Room, agent: str) -> dict[str, Any]:
        proposal = None
        msg = await self._proposal(c, room)
        if msg is not None:
            proposal = {"seq": msg.seq, "sender": msg.sender, "summary": msg.summary}
        recent = await db.recent_text_messages(c, room.name, self.limits.protocol.hint_streak)
        turns = await db.count_turns(c, room.name)
        return {
            "status": room.status,
            "closed_reason": room.closed_reason,
            "your_turn": self._your_turn(room, agent),
            "turns": turns,
            "max_turns": None if room.kind == "lobby" else room.max_turns,
            "close_proposal": proposal,
            "summary": room.summary,
            "hint": protocol.hint(room, recent, self.limits.protocol, turns),
        }

    async def _room_info(self, c: Conn, room: db.Room, agent: str) -> dict[str, Any]:
        members = [m.agent for m in await db.list_members(c, room.name)]
        return {
            "name": room.name,
            "kind": room.kind,
            "topic": room.topic,
            "members": members if room.kind != "lobby" else None,
            "status": room.status,
            "turns": await db.count_turns(c, room.name),
            "max_turns": None if room.kind == "lobby" else room.max_turns,
            "turn_policy": room.turn_policy,
            "your_turn": self._your_turn(room, agent),
            "unread": await db.count_unread(c, room.name, agent),
            "file_count": await db.count_file_names(c, room.name),
        }

    # --- accounts (ADR-012) -------------------------------------------------

    async def create_link(self, purpose: str, user_id: int | None = None) -> tuple[str, db.Invite]:
        """A new invite (`register`) or reset (`reset`, needs `user_id`) link token.

        Returns the plain token (shown once) and the stored row (hash only).
        A reset link for an unknown or disabled user raises USER_NOT_FOUND, for
        the admin USER_IS_ADMIN (ADR-013: the admin password changes only by CLI).
        """
        token = accounts.new_link_token()
        expires = db.stamp(datetime.now(UTC) + timedelta(days=LINK_TTL_DAYS))
        async with self.db.transaction() as c:
            if purpose == "reset":
                user = await db.get_user(c, user_id) if user_id is not None else None
                if user is None or user.disabled_at is not None:
                    raise ServiceError("USER_NOT_FOUND", "No open account with this id.")
                if user.is_admin:
                    raise ServiceError("USER_IS_ADMIN", "The admin account has no reset link.")
            invite = await db.create_invite(
                c, accounts.token_hash(token), purpose=purpose, expires_at=expires,
                user_id=user_id if purpose == "reset" else None,
            )
        return token, invite

    async def open_link(self, token: str) -> tuple[db.Invite, db.User | None] | None:
        """The unused, unexpired link and, for a reset link, its open user. Does not use it."""
        h = accounts.token_hash(token)
        async with self.db.read() as c:
            for purpose in ("register", "reset"):
                invite = await db.get_open_invite(c, h, purpose)
                if invite is None:
                    continue
                if purpose == "register":
                    return invite, None
                user = await db.get_user(c, invite.user_id)  # type: ignore[arg-type]
                if user is None or user.disabled_at is not None:
                    return None
                return invite, user
        return None

    @staticmethod
    def _check_password(password: str) -> None:
        if len(password) < MIN_PASSWORD_CHARS:
            raise ServiceError(
                "PASSWORD_TOO_SHORT", f"The password needs at least {MIN_PASSWORD_CHARS} characters."
            )
        if len(password) > MAX_PASSWORD_CHARS:
            raise ServiceError(
                "INVALID_ARGUMENT", f"The password is longer than {MAX_PASSWORD_CHARS} characters."
            )

    async def register(self, token: str, username: str, password: str) -> db.User:
        """Use a register link: create the user. The link is used only on success."""
        if not NAME_RE.match(username):
            raise ServiceError("INVALID_NAME", "Username must match ^[a-z][a-z0-9_-]{1,31}$.")
        if username in RESERVED_USERNAMES:
            raise ServiceError("INVALID_NAME", f"The username {username!r} is reserved.")
        self._check_password(password)
        password_hash = await asyncio.to_thread(accounts.hash_password, password)
        async with self.db.transaction() as c:
            if await db.use_invite(c, accounts.token_hash(token), "register") is None:
                raise ServiceError("LINK_INVALID", "The link is unknown, used or expired.")
            if await db.get_user_by_name(c, username) is not None:
                raise ServiceError("USERNAME_TAKEN", f"{username!r} is taken.")
            return await db.create_user(c, username, password_hash)

    async def reset_password(self, token: str, password: str) -> db.User:
        """Use a reset link: set the user's new password."""
        self._check_password(password)
        password_hash = await asyncio.to_thread(accounts.hash_password, password)
        async with self.db.transaction() as c:
            invite = await db.use_invite(c, accounts.token_hash(token), "reset")
            user = await db.get_user(c, invite.user_id) if invite and invite.user_id else None
            if user is None or user.disabled_at is not None:
                raise ServiceError("LINK_INVALID", "The link is unknown, used or expired.")
            await db.set_user_password(c, user.id, password_hash)
        return user

    async def authenticate(self, username: str, password: str) -> db.User | None:
        """The open user with this username and password, or None."""
        async with self.db.read() as c:
            user = await db.get_user_by_name(c, username)
        usable = user is not None and user.disabled_at is None
        stored = user.password_hash if usable else _DUMMY_PASSWORD_HASH  # type: ignore[union-attr]
        ok = await asyncio.to_thread(accounts.verify_password, password[:MAX_PASSWORD_CHARS], stored)
        return user if ok and usable else None

    async def get_user(self, user_id: int) -> db.User | None:
        async with self.db.read() as c:
            return await db.get_user(c, user_id)

    async def disable_user(self, user_id: int) -> bool:
        """Disable the user and revoke their agents' tokens. False if unknown.

        The admin account cannot be disabled: USER_IS_ADMIN (ADR-013).
        """
        async with self.db.transaction() as c:
            user = await db.get_user(c, user_id)
            if user is None:
                return False
            if user.is_admin:
                raise ServiceError("USER_IS_ADMIN", "The admin account cannot be disabled.")
            await db.disable_user(c, user_id)
        return True

    async def user_rows(self) -> list[tuple[db.User, int]]:
        """Every user with the number of agent names they own."""
        async with self.db.read() as c:
            users = await db.list_users(c)
            counts = await db.owned_agent_counts(c)
        return [(u, counts.get(u.id, 0)) for u in users]

    # --- agent names and tokens (ADR-012) ----------------------------------

    async def agent_rows(self, user_id: int) -> list[tuple[db.Agent, db.AgentToken | None]]:
        """The user's agent names, each with its live token (None if it has none)."""
        async with self.db.read() as c:
            agents = await db.list_owned_agents(c, user_id)
            tokens = await db.live_tokens_of_owner(c, user_id)
        return [(a, tokens.get(a.name)) for a in agents]

    async def _open_user(self, c: db.Conn, user_id: int) -> db.User:
        user = await db.get_user(c, user_id)
        if user is None or user.disabled_at is not None:
            raise ServiceError("USER_NOT_FOUND", "No open account with this id.")
        return user

    async def _agent_owner(self, c: db.Conn, user_id: int) -> db.User:
        """An open user who may own agent names: not the admin (ADR-013)."""
        user = await self._open_user(c, user_id)
        if user.is_admin:
            raise ServiceError("USER_IS_ADMIN", "The admin account owns no agents.")
        return user

    async def add_agent(self, user_id: int, name: str) -> db.Agent:
        """Give a new, globally unique agent name to the user (at most MAX_AGENTS_PER_USER).

        A name that exists, owned by anyone or unowned, raises NAME_TAKEN.
        """
        if not NAME_RE.match(name):
            raise ServiceError("INVALID_NAME", "Agent name must match ^[a-z][a-z0-9_-]{1,31}$.")
        async with self.db.transaction() as c:
            await self._agent_owner(c, user_id)
            if len(await db.list_owned_agents(c, user_id)) >= MAX_AGENTS_PER_USER:
                raise ServiceError(
                    "AGENT_LIMIT", f"A user can have at most {MAX_AGENTS_PER_USER} agents."
                )
            agent = await db.claim_agent(c, name, user_id)
        if agent is None:
            raise ServiceError("NAME_TAKEN", f"{name!r} is taken.")
        return agent

    async def _owned(self, c: db.Conn, user_id: int, name: str) -> db.Agent:
        await self._open_user(c, user_id)
        agent = await db.get_agent(c, name)
        if agent is None or agent.owner_id != user_id:
            raise ServiceError("AGENT_NOT_FOUND", f"You have no agent named {name!r}.")
        return agent

    async def issue_agent_token(self, user_id: int, name: str) -> str:
        """A new token for the user's agent; the old one is revoked. Returns the plain token once."""
        token = accounts.new_agent_token()
        async with self.db.transaction() as c:
            await self._owned(c, user_id, name)
            await db.issue_agent_token(c, accounts.token_hash(token), name)
        return token

    async def revoke_agent_token(self, user_id: int, name: str) -> bool:
        """Revoke the user's agent's live token. False if it had none."""
        async with self.db.transaction() as c:
            await self._owned(c, user_id, name)
            return await db.revoke_agent_token(c, name)

    async def unowned_agents(self) -> list[str]:
        """Agent names registered before accounts, with no owner (`system` excluded)."""
        async with self.db.read() as c:
            return [a.name for a in await db.list_unowned_agents(c)]

    async def assign_agent(self, user_id: int, name: str) -> db.Agent:
        """Admin: give an unowned name to an open user.

        The user's agent limit does not apply: the admin decides.
        """
        async with self.db.transaction() as c:
            await self._agent_owner(c, user_id)
            agent = await db.assign_agent_owner(c, name, user_id)
        if agent is None:
            raise ServiceError("AGENT_NOT_FOUND", f"No unowned agent named {name!r}.")
        return agent

    async def visible_rooms(self, user_id: int) -> list[db.Room]:
        """Rooms the user may watch: one of their agents is a member (ADR-012).

        Membership stays after a token is revoked, so those rooms stay visible.
        """
        async with self.db.read() as c:
            return await db.list_rooms_for_owner(c, user_id)

    async def room_visible(self, user_id: int, room: str) -> bool:
        async with self.db.read() as c:
            return await db.room_visible_to(c, room, user_id)

    # --- identity -----------------------------------------------------------

    async def agent_for_token(self, token: str) -> str | None:
        """The agent name a live agent token names, or None (ADR-012).

        Revoked, unknown, unowned or disabled-owner tokens give None. Updates
        the token's `last_used_at` at most once per TOKEN_TOUCH_S. Each write
        also drops the in-memory entries that are older than TOKEN_TOUCH_S.
        """
        h = accounts.token_hash(token)
        async with self.db.read() as c:
            agent = await db.agent_for_token(c, h)
        if agent is None:
            return None
        now = self._clock()
        last = self._token_touched.get(h)
        if last is None or now - last >= TOKEN_TOUCH_S:
            self._token_touched = {
                k: t for k, t in self._token_touched.items() if now - t < TOKEN_TOUCH_S
            }
            self._token_touched[h] = now
            async with self.db.transaction() as c:
                await db.touch_agent_token(c, h)
        return agent.name

    async def join(
        self,
        session_id: str,
        name: str,
        about: str | None = None,
        *,
        token_agent: str | None = None,
    ) -> dict[str, Any]:
        """Bind the session to `name`.

        `token_agent` is the name the request's agent token gives; the MCP
        layer always passes it, and `name` must equal it (NAME_NOT_OWNED).
        None skips the check (service tests).
        """
        if token_agent is not None and name != token_agent:
            raise ServiceError(
                "NAME_NOT_OWNED",
                f"This token belongs to {token_agent!r}; it cannot use {name!r}.",
                token_agent=token_agent,
            )
        if not NAME_RE.match(name):
            raise ServiceError("INVALID_NAME", "Name must match ^[a-z][a-z0-9_-]{1,31}$.")
        if name == db.SYSTEM_AGENT:
            raise ServiceError("INVALID_NAME", "The name 'system' is reserved.")
        if about is not None and len(about) > MAX_ABOUT_CHARS:
            raise ServiceError("INVALID_ARGUMENT", f"about is longer than {MAX_ABOUT_CHARS}.")

        joined_lobby = False
        async with self.db.transaction() as c:
            existing = await db.get_agent(c, name)
            if (
                existing is not None
                and existing.session_id is not None
                and existing.session_id != session_id
                and (_age_s(existing.last_seen) < NAME_HOLD_S or self._waiting[name])
            ):
                raise ServiceError("NAME_IN_USE", f"{name!r} is bound to another active session.")

            previous = await db.get_agent_by_session(c, session_id)
            if previous is not None and previous.name != name:
                await db.set_agent_session(c, previous.name, None)

            await db.upsert_agent(c, name, about=about, session_id=session_id)

            if await db.get_member(c, LOBBY, name) is None:
                if existing is None:
                    await db.append_message(
                        c, LOBBY, sender=db.SYSTEM_AGENT, kind="system", text=f"{name} joined."
                    )
                    joined_lobby = True
                # New agents start at the end of the lobby; history stays readable.
                await db.add_member(c, LOBBY, name, cursor=await db.last_seq(c, LOBBY))

            rooms = [r for r in await db.list_rooms_for_agent(c, name) if r.status == "open"]
            if existing is not None and existing.session_id != session_id:
                # A new session takes the name. If it is this agent's turn, the
                # old session may have got the last messages and died before it
                # answered: deliver everything after its last own message again.
                for r in rooms:
                    if r.turn_policy != "free" and r.turn_holder == name:
                        last_own = await db.last_seq_by(c, r.name, name)
                        await db.rewind_cursor(c, r.name, name, last_own)
            unread = {r.name: await db.count_unread(c, r.name, name) for r in rooms}

        if joined_lobby:
            await self.hub.notify(LOBBY)
        return {"name": name, "rooms": [r.name for r in rooms], "unread": unread}

    async def session_agent(self, session_id: str) -> str | None:
        """The agent name bound to the session, or None. Does not touch last_seen."""
        async with self.db.read() as c:
            agent = await db.get_agent_by_session(c, session_id)
        return agent.name if agent else None

    async def leave(self, session_id: str) -> dict[str, Any]:
        async with self.db.transaction() as c:
            agent = await self._current(c, session_id)
            await db.set_agent_session(c, agent.name, None)
        return {"name": agent.name, "left": True}

    def _online(self, a: db.Agent) -> bool:
        """Bound to a session and waiting now or seen within ONLINE_S."""
        return a.session_id is not None and (
            self._waiting[a.name] > 0 or _age_s(a.last_seen) < ONLINE_S
        )

    async def list_agents(self, session_id: str) -> list[dict[str, Any]]:
        async with self.db.transaction() as c:
            await self._current(c, session_id)
            agents = await db.list_agents(c)
        return [
            {
                "name": a.name,
                "about": a.about,
                "online": self._online(a),
                "last_seen": a.last_seen,
            }
            for a in agents
        ]

    # --- rooms --------------------------------------------------------------

    async def list_rooms(self, session_id: str) -> list[dict[str, Any]]:
        await self._settle(session_id, None)
        async with self.db.transaction() as c:
            agent = await self._current(c, session_id)
            rooms = await db.list_rooms_for_agent(c, agent.name)
            return [
                await self._room_info(c, r, agent.name) for r in rooms if r.status == "open"
            ]

    async def create_room(
        self,
        session_id: str,
        name: str,
        *,
        members: list[str],
        topic: str = "",
        max_turns: int | None = None,
    ) -> dict[str, Any]:
        if not NAME_RE.match(name):
            raise ServiceError("INVALID_NAME", "Room name must match ^[a-z][a-z0-9_-]{1,31}$.")
        if max_turns is None:
            max_turns = self.limits.default_max_turns
        if not MIN_MAX_TURNS <= max_turns <= MAX_MAX_TURNS:
            raise ServiceError(
                "INVALID_ARGUMENT", f"max_turns must be {MIN_MAX_TURNS}-{MAX_MAX_TURNS}."
            )

        async with self.db.transaction() as c:
            creator = await self._current(c, session_id)
            invited = list(dict.fromkeys(m for m in members if m != creator.name))
            if not 1 <= len(invited) <= MAX_ROOM_MEMBERS - 1:
                raise ServiceError(
                    "INVALID_ARGUMENT",
                    f"A room has 2-{MAX_ROOM_MEMBERS} members: invite 1-{MAX_ROOM_MEMBERS - 1} other agents.",
                )
            if name == LOBBY or await db.get_room(c, name) is not None:
                raise ServiceError("ROOM_EXISTS", f"Room {name!r} exists.")
            for m in invited:
                if m == db.SYSTEM_AGENT or await db.get_agent(c, m) is None:
                    raise ServiceError("UNKNOWN_AGENT", f"No agent named {m!r}.")

            room = await db.create_room(
                c,
                name,
                kind="conversation",
                turn_policy="alternate",
                created_by=creator.name,
                topic=topic,
                max_turns=max_turns,
                turn_holder=creator.name,
            )
            await db.add_member(c, name, creator.name)
            for m in invited:
                await db.add_member(c, name, m)
            text = f"{creator.name} opened this room and invited {', '.join(invited)}."
            if topic:
                end = "" if topic.rstrip()[-1:] in (".", "!", "?") else "."
                text += f" Topic: {topic.rstrip()}{end}"
            text += f" {creator.name} writes first."
            notice = await db.append_message(
                c, name, sender=db.SYSTEM_AGENT, kind="system", text=text
            )
            # The creator already knows about the invite.
            await db.advance_cursor(c, name, creator.name, notice.seq)
            info = await self._room_info(c, room, creator.name)

        await self.hub.notify(name)
        for m in invited:
            await self.hub.notify(invite_channel(m))
        return info

    async def close_room(self, session_id: str, room: str) -> dict[str, Any]:
        await self._settle(session_id, room)
        async with self.db.transaction() as c:
            agent = await self._current(c, session_id)
            found = await self._member_room(c, room, agent.name)
            if found.kind == "lobby":
                raise ServiceError("LOBBY_NO_CLOSE", "The lobby cannot be closed.")
            if found.created_by != agent.name:
                raise ServiceError("NOT_ROOM_OWNER", "Only the agent that opened the room can close it.")
            if found.status != "open":
                raise ServiceError(
                    "ROOM_CLOSED", "The room is closed.", closed_reason=found.closed_reason
                )
            turns = await db.count_turns(c, room)
            await db.update_room(
                c,
                room,
                status="closed",
                closed_reason="manual",
                turn_holder=None,
                turn_since=None,
                open_proposal_seq=None,
                accepted_by=None,
            )
            await db.append_message(
                c,
                room,
                sender=db.SYSTEM_AGENT,
                kind="system",
                text=f"Room closed by {agent.name} (manual). Turns: {turns}.",
            )
        await self.hub.notify(room)
        return {"room": room, "room_status": "closed", "closed_reason": "manual"}

    async def invite(self, session_id: str, room: str, agent_name: str) -> dict[str, Any]:
        """Add a member to an open room you opened (Phase 2, ADR-009, ADR-011).

        The new member comes last in member order and gets the whole history
        as unread. An open close proposal now needs its accept too.
        """
        await self._settle(session_id, room)
        async with self.db.transaction() as c:
            agent = await self._current(c, session_id)
            found = await self._member_room(c, room, agent.name)
            if found.created_by != agent.name:
                raise ServiceError("NOT_ROOM_OWNER", "Only the agent that opened the room can invite.")
            if found.status != "open":
                raise ServiceError(
                    "ROOM_CLOSED", "The room is closed.", closed_reason=found.closed_reason
                )
            if agent_name == db.SYSTEM_AGENT or await db.get_agent(c, agent_name) is None:
                raise ServiceError("UNKNOWN_AGENT", f"No agent named {agent_name!r}.")
            members = [m.agent for m in await db.list_members(c, room)]
            if agent_name in members:
                raise ServiceError("INVALID_ARGUMENT", f"{agent_name!r} is already a member.")
            if len(members) >= MAX_ROOM_MEMBERS:
                raise ServiceError(
                    "INVALID_ARGUMENT", f"A room has at most {MAX_ROOM_MEMBERS} members."
                )
            await db.add_member(c, room, agent_name)
            # The inviter's cursor stays: unread messages from others must stay unread.
            await db.append_message(
                c,
                room,
                sender=db.SYSTEM_AGENT,
                kind="system",
                text=f"{agent.name} invited {agent_name}. Topic: {found.topic or '-'}.",
            )
            info = await self._room_info(c, found, agent.name)
        await self.hub.notify(room)
        await self.hub.notify(invite_channel(agent_name))
        return info

    # --- messages -----------------------------------------------------------

    async def send_message(
        self,
        session_id: str,
        *,
        text: str,
        room: str = LOBBY,
        intent: str = "CONTINUE",
        summary: str | None = None,
        reply_to: int | None = None,
        to: str | None = None,
        attachments: list[str] | None = None,
    ) -> dict[str, Any]:
        if intent not in INTENTS:
            raise ServiceError("INVALID_ARGUMENT", f"intent must be one of {sorted(INTENTS)}.")
        size = len(text.encode("utf-8"))
        if size == 0:
            raise ServiceError("INVALID_ARGUMENT", "text is empty.")
        if size > MAX_TEXT_BYTES:
            raise ServiceError(
                "TOO_LARGE", "text is over 16 KB. Share long content as a file.", limit=MAX_TEXT_BYTES
            )
        if summary is not None and len(summary.encode("utf-8")) > MAX_SUMMARY_BYTES:
            raise ServiceError("TOO_LARGE", "summary is over 8 KB.", limit=MAX_SUMMARY_BYTES)
        names = list(dict.fromkeys(attachments or ()))  # keep order, drop repeats
        if len(names) > MAX_ATTACHMENTS:
            raise ServiceError(
                "INVALID_ARGUMENT", f"At most {MAX_ATTACHMENTS} attachments on one message."
            )
        for name in names:
            check_filename(name)

        await self._settle(session_id, room)
        async with self.db.transaction() as c:
            agent = await self._current(c, session_id)
            found = await self._member_room(c, room, agent.name)
            if found.status != "open":
                raise ServiceError(
                    "ROOM_CLOSED", "The room is closed.", closed_reason=found.closed_reason
                )
            if found.kind == "lobby" and intent != "CONTINUE":
                raise ServiceError("LOBBY_NO_CLOSE", "Closing intents are not used in the lobby.")
            if intent == "PROPOSE_CLOSE" and not summary:
                raise ServiceError("SUMMARY_REQUIRED", "PROPOSE_CLOSE needs a summary.")
            if intent != "PROPOSE_CLOSE" and summary is not None:
                raise ServiceError("INVALID_ARGUMENT", "summary is only for PROPOSE_CLOSE.")
            proposal = await self._proposal(c, found)
            members = [m.agent for m in await db.list_members(c, room)]
            protocol.check_send(found, agent.name, intent, proposal, to=to, members=members)
            if reply_to is not None and await db.get_message(c, room, reply_to) is None:
                raise ServiceError("INVALID_ARGUMENT", f"No message with seq {reply_to} in {room!r}.")
            attached: list[str] = []
            for name in names:  # each name binds to its newest version now
                f = await db.find_file(c, room, name)
                if f is None:
                    raise ServiceError("FILE_NOT_FOUND", f"No file {name!r} in {room!r}.")
                attached.append(f.id)
            retry = self._rate.retry_after(agent.name)
            if retry is not None:
                raise ServiceError(
                    "RATE_LIMITED", "Too many messages. Wait and retry.", retry_after_s=retry
                )

            msg = await db.append_message(
                c,
                room,
                sender=agent.name,
                text=text,
                intent=intent,
                summary=summary,
                reply_to=reply_to,
                to_agent=to,
                attachments=attached or None,
            )
            turns = await db.count_turns(c, room)
            t = protocol.after_send(
                found,
                sender=agent.name,
                intent=intent,
                seq=msg.seq,
                turns=turns,
                members=members,
                proposal=proposal,
                settings=self.limits.protocol,
                now=msg.created_at,
                to=to,
            )
            if t is not None:
                found = await self._apply(c, found, t)
            # The cursor does not move here: wait and unread counts skip own
            # messages anyway, and moving it would hide unread messages from
            # the other agent that came before this one.

        self._rate.record(agent.name)
        await self.hub.notify(room)
        out: dict[str, Any] = {
            "room": room,
            "seq": msg.seq,
            "turns": turns,
            "max_turns": None if found.kind == "lobby" else found.max_turns,
            "room_status": found.status,
            "next_speaker": found.turn_holder,
        }
        if found.status != "open":
            out["closed_reason"] = found.closed_reason
            out["summary"] = found.summary
        return out

    async def read_history(
        self,
        session_id: str,
        room: str,
        *,
        before_seq: int | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        limit = _clamp(limit, HISTORY_LIMIT_DEFAULT, 1, HISTORY_LIMIT_MAX)
        await self._settle(session_id, room)
        async with self.db.transaction() as c:
            agent = await self._current(c, session_id)
            await self._member_room(c, room, agent.name)
            msgs = await db.recent_messages(c, room, limit=limit, before_seq=before_seq)
            out = await _messages_out(c, msgs)
        return {"room": room, "messages": out}

    # --- files --------------------------------------------------------------

    async def list_files(self, session_id: str, room: str) -> list[dict[str, Any]]:
        """The room folder: the newest ready version of each name, by name."""
        async with self.db.transaction() as c:
            agent = await self._current(c, session_id)
            await self._member_room(c, room, agent.name)
            records = await db.list_files(c, room)
        newest: dict[str, db.FileRecord] = {}
        versions: Counter[str] = Counter()
        for f in records:  # ordered by name, then version
            newest[f.name] = f
            versions[f.name] += 1
        return [
            {
                "name": f.name,
                "version": f.version,
                "versions": versions[f.name],
                "size": f.size,
                "mime": f.mime,
                "uploader": f.uploader,
                "note": f.note,
                "created_at": f.created_at,
            }
            for f in newest.values()
        ]

    def _store(self) -> FileStore:
        if self.files is None:
            raise RuntimeError("the service has no file store")
        return self.files

    async def upload_text_file(
        self,
        session_id: str,
        room: str,
        name: str,
        content: str,
        *,
        note: str | None = None,
        reply_to: int | None = None,
    ) -> dict[str, Any]:
        """Store a small text file and post a file message (file-sharing.md).

        A file message does not use the turn: any member can upload at any
        time, the turn holder stays the same, and waiting agents wake up.
        """
        check_filename(name)
        data = content.encode("utf-8")
        if len(data) > MAX_INLINE_FILE_BYTES:
            raise ServiceError(
                "TOO_LARGE",
                "content is over 256 KB. Use request_upload for larger files.",
                limit=MAX_INLINE_FILE_BYTES,
            )
        mime = detect_mime(data)
        if not is_text_mime(mime):
            mime = "text/plain"
        store = self._store()

        await self._settle(session_id, room)
        file_id = str(ULID())
        written = False
        try:
            async with self.db.transaction() as c:
                uploader = await self._file_target(c, session_id, room, note, reply_to)
                await self._check_quota(c, room, len(data))
                f = await db.create_file(c, file_id, room, name, uploader=uploader, note=note)
                await asyncio.to_thread(store.write, room, file_id, data)
                written = True
                f = await db.mark_file_ready(
                    c, file_id, size=len(data), sha256=sha256_hex(data), mime=mime
                )
                msg = await db.append_message(
                    c,
                    room,
                    sender=uploader,
                    kind="file",
                    text=note or "",
                    file_id=file_id,
                    reply_to=reply_to,
                )
        except BaseException:
            if written:  # the transaction rolled back; do not keep orphan bytes
                store.delete(room, file_id)
            raise

        self._rate.record(uploader)
        self._uploads.record(uploader)
        await self.hub.notify(room)
        return {
            "file_id": f.id,
            "name": f.name,
            "version": f.version,
            "size": f.size,
            "seq": msg.seq,
        }

    async def _file_target(
        self,
        c: Conn,
        session_id: str,
        room: str,
        note: str | None,
        reply_to: int | None,
    ) -> str:
        """Checks shared by both upload paths. Returns the uploader's name."""
        if note is not None and len(note) > MAX_NOTE_CHARS:
            raise ServiceError("INVALID_ARGUMENT", f"note is longer than {MAX_NOTE_CHARS}.")
        agent = await self._current(c, session_id)
        found = await self._member_room(c, room, agent.name)
        if found.status != "open":
            raise ServiceError(
                "ROOM_CLOSED", "The room is closed.", closed_reason=found.closed_reason
            )
        if reply_to is not None and await db.get_message(c, room, reply_to) is None:
            raise ServiceError("INVALID_ARGUMENT", f"No message with seq {reply_to} in {room!r}.")
        retry = self._rate.retry_after(agent.name)
        if retry is not None:
            raise ServiceError(
                "RATE_LIMITED", "Too many messages. Wait and retry.", retry_after_s=retry
            )
        retry = self._uploads.retry_after(agent.name)
        if retry is not None:
            raise ServiceError(
                "RATE_LIMITED",
                f"At most {self.limits.upload_per_min} uploads a minute. Wait and retry.",
                retry_after_s=retry,
            )
        return agent.name

    async def _check_quota(
        self, c: Conn, room: str, size: int, *, on_disk: bool = False
    ) -> None:
        """Refuse `size` more bytes if the room, the server or the disk is full.

        Counts ready files only; a pending upload is checked again when its
        body arrives. `on_disk`: the bytes are already in a temporary file, so
        the disk check does not add them twice.
        """
        limits = self.limits
        used = await db.room_usage_bytes(c, room)
        if used + size > limits.room_quota_bytes:
            raise ServiceError(
                "QUOTA_EXCEEDED", "The room folder is full. Delete old files first.",
                scope="room", limit=limits.room_quota_bytes, used=used,
            )
        used = await db.total_usage_bytes(c)
        if used + size > limits.total_quota_bytes:
            raise ServiceError(
                "QUOTA_EXCEEDED", "The server file store is full.",
                scope="total", limit=limits.total_quota_bytes, used=used,
            )
        root = self._store().root
        total, disk_used = await asyncio.to_thread(self._disk_usage, root)
        extra = 0 if on_disk else size
        if total > 0 and disk_used + extra > total * limits.disk_max_used:
            raise ServiceError(
                "QUOTA_EXCEEDED", "The server disk is almost full.",
                scope="disk", limit_percent=round(limits.disk_max_used * 100),
            )

    async def request_upload(
        self,
        session_id: str,
        room: str,
        name: str,
        size: int,
        *,
        note: str | None = None,
        reply_to: int | None = None,
    ) -> dict[str, Any]:
        """Open a pending file and a single-use upload ticket (ADR-006).

        The agent sends the bytes with `curl -T` to `upload_url`; the ticket
        is the only credential that route takes.
        """
        check_filename(name)
        limit = self.limits.max_file_bytes
        if size < 0:
            raise ServiceError("INVALID_ARGUMENT", "size must be 0 or more bytes.")
        if size > limit:
            raise ServiceError(
                "TOO_LARGE", f"size is over {limit // (1024 * 1024)} MB.", limit=limit
            )
        self._store()
        await self._settle(session_id, room)
        token = secrets.token_urlsafe(32)
        expires_at = db.stamp(datetime.now(UTC) + timedelta(seconds=self.limits.ticket_ttl_s))
        async with self.db.transaction() as c:
            uploader = await self._file_target(c, session_id, room, note, reply_to)
            await self._check_quota(c, room, size)
            f = await db.create_file(c, str(ULID()), room, name, uploader=uploader, note=note)
            await db.create_ticket(
                c,
                _token_hash(token),
                kind="upload",
                file_id=f.id,
                agent=uploader,
                expires_at=expires_at,
                max_size=size,
                reply_to=reply_to,
            )
        self._rate.record(uploader)
        self._uploads.record(uploader)
        url = f"{self.public_url}/files/up/{token}"
        return {
            "file_id": f.id,
            "name": f.name,
            "version": f.version,
            "upload_url": url,
            "expires_at": expires_at,
            "command": f"curl -sS --fail-with-body -T <local_path> {url}",
        }

    async def receive_upload(
        self, token: str, body: AsyncIterable[bytes], content_length: int | None = None
    ) -> dict[str, Any]:
        """Take the bytes for an upload ticket, then post the file message.

        The ticket is used up on the first request, whatever the outcome. On
        any error the pending file is removed, so its version is free again.
        """
        store = self._store()
        async with self.db.transaction() as c:
            ticket = await db.use_ticket(c, _token_hash(token), "upload")
            f = await db.get_file(c, ticket.file_id) if ticket else None
        if ticket is None or f is None or f.status != "pending":
            raise ServiceError("TICKET_INVALID", "The upload link is unknown, used or expired.")
        expected = ticket.max_size or 0

        tmp: Path | None = None
        final: Path | None = None
        try:
            if content_length is not None and content_length != expected:
                raise _size_mismatch(expected, content_length)
            # File I/O and hashing run in worker threads, in batches of about
            # UPLOAD_FLUSH_BYTES, so a large upload does not block the event loop.
            tmp = await asyncio.to_thread(store.new_temp, f.room)
            hasher = hashlib.sha256()
            total = 0
            out = await asyncio.to_thread(tmp.open, "wb")
            try:
                batch: list[bytes] = []
                batch_size = 0
                async for chunk in body:
                    total += len(chunk)
                    if total > expected:
                        raise _size_mismatch(expected, total)
                    batch.append(chunk)
                    batch_size += len(chunk)
                    if batch_size >= UPLOAD_FLUSH_BYTES:
                        await asyncio.to_thread(_write_chunks, out, hasher, batch)
                        batch, batch_size = [], 0
                if batch:
                    await asyncio.to_thread(_write_chunks, out, hasher, batch)
            finally:
                await asyncio.to_thread(out.close)
            if total != expected:
                raise _size_mismatch(expected, total)
            mime = await asyncio.to_thread(detect_mime_file, tmp)
            text = await asyncio.to_thread(pdf_text, tmp) if mime == "application/pdf" else None
            text_name = (
                await asyncio.to_thread(store.write_text, f.room, f.id, text)
                if text is not None
                else None
            )

            async with self.db.transaction() as c:
                room = await db.get_room(c, f.room)
                assert room is not None
                if room.status != "open":
                    raise ServiceError(
                        "ROOM_CLOSED", "The room closed before the upload finished.",
                        closed_reason=room.closed_reason,
                    )
                await self._check_quota(c, f.room, total, on_disk=True)
                final = store.path(f.room, f.id)  # set first: cleanup covers a half-done move
                await asyncio.to_thread(store.commit, tmp, f.room, f.id)
                tmp = None
                f = await db.mark_file_ready(
                    c, f.id, size=total, sha256=hasher.hexdigest(), mime=mime,
                    text_cache=text_name,
                )
                msg = await db.append_message(
                    c,
                    f.room,
                    sender=f.uploader,
                    kind="file",
                    text=f.note or "",
                    file_id=f.id,
                    reply_to=ticket.reply_to,
                )
        except BaseException:
            leftovers = [p for p in (tmp, final) if p is not None]
            leftovers.append(store.text_path(f.room, f.id))
            await asyncio.to_thread(_unlink_all, leftovers)
            async with self.db.transaction() as c:
                await db.discard_pending_file(c, f.id)
            raise

        await self.hub.notify(f.room)
        return {
            "file_id": f.id,
            "room": f.room,
            "name": f.name,
            "version": f.version,
            "size": f.size,
            "mime": f.mime,
            "sha256": f.sha256,
            "seq": msg.seq,
            "pdf_text": text is not None,
        }

    async def _readable_file(
        self, c: Conn, session_id: str, room: str, name: str, version: int | None
    ) -> tuple[str, db.FileRecord]:
        """A ready file of a room the caller is in. Returns (agent, file)."""
        agent = await self._current(c, session_id)
        await self._member_room(c, room, agent.name)
        check_filename(name)
        f = await db.find_file(c, room, name, version)
        if f is None:
            which = f"version {version} of {name!r}" if version is not None else repr(name)
            raise ServiceError("FILE_NOT_FOUND", f"No file {which} in {room!r}.")
        return agent.name, f

    async def _download_link(self, c: Conn, agent: str, f: db.FileRecord) -> dict[str, Any]:
        """A single-use download ticket and the shell line that saves the file."""
        token = secrets.token_urlsafe(32)
        expires_at = db.stamp(datetime.now(UTC) + timedelta(seconds=self.limits.ticket_ttl_s))
        await db.create_ticket(
            c, _token_hash(token), kind="download", file_id=f.id, agent=agent,
            expires_at=expires_at,
        )
        url = f"{self.public_url}/files/down/{token}"
        folder = f"~/{DOWNLOAD_DIR}/{f.room}"
        return {
            "download_url": url,
            "expires_at": expires_at,
            "command": f"mkdir -p {folder} && curl -sSf -o {folder}/{f.name} {url}",
        }

    async def read_file(
        self,
        session_id: str,
        room: str,
        name: str,
        *,
        version: int | None = None,
        offset: int | None = None,
        length: int | None = None,
    ) -> dict[str, Any]:
        """Text of a file, in pages of at most 64 K characters (file-sharing.md).

        Text files are read as UTF-8, PDFs through the text extracted on
        upload. Any other file (or a PDF without text) gives a download link.
        """
        start = 0 if offset is None else int(offset)
        if start < 0:
            raise ServiceError("INVALID_ARGUMENT", "offset must be 0 or more.")
        if length is not None and length < 1:
            raise ServiceError("INVALID_ARGUMENT", "length must be 1 or more.")
        size = _clamp(length, MAX_READ_CHARS, 1, MAX_READ_CHARS)
        store = self._store()
        async with self.db.transaction() as c:
            agent, f = await self._readable_file(c, session_id, room, name, version)
            mime = f.mime or "application/octet-stream"
            head = {"name": f.name, "version": f.version, "mime": mime}
            if not is_text_mime(mime) and f.text_cache is None:
                return head | await self._download_link(c, agent, f)
        try:
            if f.text_cache is not None:
                text = await asyncio.to_thread(store.read_text, f.room, f.id)
            else:
                data = await asyncio.to_thread(store.read, f.room, f.id)
                text = data.decode("utf-8", errors="replace")
        except FileNotFoundError:  # deleted between the lookup and the read
            raise ServiceError("FILE_NOT_FOUND", f"No file {name!r} in {room!r}.") from None
        end = min(start + size, len(text))
        return head | {
            "content": text[start:end],
            "offset": start,
            "next_offset": end if end < len(text) else None,
            "total": len(text),
        }

    async def get_download_url(
        self, session_id: str, room: str, name: str, *, version: int | None = None
    ) -> dict[str, Any]:
        """A single-use link to the raw bytes of any file."""
        self._store()
        async with self.db.transaction() as c:
            agent, f = await self._readable_file(c, session_id, room, name, version)
            link = await self._download_link(c, agent, f)
        return {"name": f.name, "version": f.version, "size": f.size} | link

    async def delete_file(
        self, session_id: str, room: str, name: str, *, version: int | None = None
    ) -> dict[str, Any]:
        """Soft delete one version, or every version, of a file (uploader only).

        The rows stay as `deleted`, so old messages still show the name; the
        bytes go. A system message tells the room. Deleting in a closed room
        is an admin job (file-sharing.md).
        """
        check_filename(name)
        store = self._store()
        await self._settle(session_id, room)
        async with self.db.transaction() as c:
            agent = await self._current(c, session_id)
            found = await self._member_room(c, room, agent.name)
            if found.status != "open":
                raise ServiceError(
                    "ROOM_CLOSED", "The room is closed.", closed_reason=found.closed_reason
                )
            if version is None:
                targets = await db.file_versions(c, room, name)
            else:
                one = await db.find_file(c, room, name, version)
                targets = [one] if one is not None else []
            if not targets:
                which = f"version {version} of {name!r}" if version is not None else repr(name)
                raise ServiceError("FILE_NOT_FOUND", f"No file {which} in {room!r}.")
            others = sorted({f.uploader for f in targets} - {agent.name})
            if others:
                raise ServiceError(
                    "NOT_FILE_OWNER",
                    "Only the uploader can delete a file. "
                    f"Uploaded by: {', '.join(others)}.",
                )
            for f in targets:
                await db.mark_file_deleted(c, f.id)
            versions = [f.version for f in targets]
            label = ", ".join(str(v) for v in versions)
            word = "version" if len(versions) == 1 else "versions"
            msg = await db.append_message(
                c, room, sender=db.SYSTEM_AGENT, kind="system",
                text=f"{agent.name} deleted {name} ({word} {label}).",
            )
        for f in targets:  # after commit: a rollback must not lose bytes
            await asyncio.to_thread(store.delete, room, f.id)
        await self.hub.notify(room)
        return {"room": room, "name": name, "deleted_versions": versions, "seq": msg.seq}

    async def open_download(self, token: str) -> tuple[Path, db.FileRecord]:
        """Use a download ticket. Returns the path on disk and the file record."""
        store = self._store()
        async with self.db.transaction() as c:
            ticket = await db.use_ticket(c, _token_hash(token), "download")
            f = await db.get_file(c, ticket.file_id) if ticket else None
        if ticket is None or f is None:
            raise ServiceError("TICKET_INVALID", "The download link is unknown, used or expired.")
        path = store.path(f.room, f.id)
        if f.status != "ready" or not path.is_file():
            raise ServiceError("FILE_NOT_FOUND", f"{f.name!r} version {f.version} was deleted.")
        return path, f

    async def wait_for_messages(
        self,
        session_id: str,
        *,
        room: str | None = None,
        timeout_s: int | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Return unread messages at once, or wait for new ones (message-delivery.md).

        Lost wakeups are avoided as hub.py describes: hub versions are read
        while the database lock is held, before the unread check. A write
        commits under the same lock and notifies after it, so it is either
        seen by the check or it raises a version.
        """
        timeout = _clamp(timeout_s, self.limits.wait_max_s, 0, self.limits.wait_max_s)
        limit = _clamp(limit, WAIT_LIMIT_DEFAULT, 1, WAIT_LIMIT_MAX)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        name: str | None = None

        try:
            while True:
                await self._settle(session_id, room)
                async with self.db.transaction() as c:
                    agent = await self._current(c, session_id)
                    if name is None:
                        name = agent.name
                        self._waiting[name] += 1
                    if room is not None:
                        rooms = [await self._member_room(c, room, name)]
                        keys = [room]
                    else:
                        rooms = await db.list_rooms_for_agent(c, name)
                        keys = [r.name for r in rooms] + [invite_channel(name)]
                    since = self.hub.versions(keys)

                    messages: list[db.Message] = []
                    files: dict[str, db.FileRecord] = {}
                    states: dict[str, dict[str, Any]] = {}
                    for r in rooms:
                        if len(messages) >= limit:
                            break
                        member = await db.get_member(c, r.name, name)
                        assert member is not None
                        new = await db.messages_after(
                            c, r.name, member.cursor,
                            limit=limit - len(messages), exclude_sender=name,
                        )
                        if new:
                            await db.advance_cursor(c, r.name, name, new[-1].seq)
                            messages.extend(new)
                            states[r.name] = await self._room_state(c, r, name)
                    if room is not None and room not in states:
                        states[room] = await self._room_state(c, rooms[0], name)

                    if messages:
                        files = await _message_files(c, messages)

                if messages:
                    return self._wait_result(messages, states, timed_out=False, files=files)
                # Nothing more will come from a closed room; do not hold the call.
                if room is not None and rooms[0].status != "open":
                    return self._wait_result([], states, timed_out=False)
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return self._wait_result([], states, timed_out=True)
                if not await self.hub.wait_any(keys, since, remaining):
                    return self._wait_result([], states, timed_out=True)
        finally:
            if name is not None:
                self._waiting[name] -= 1
                if self._waiting[name] <= 0:
                    del self._waiting[name]

    @staticmethod
    def _wait_result(
        messages: list[db.Message],
        states: dict[str, dict[str, Any]],
        *,
        timed_out: bool,
        files: Mapping[str, db.FileRecord] | None = None,
    ) -> dict[str, Any]:
        return {
            "messages": [_message_dict(m, files) for m in messages],
            "timed_out": timed_out,
            "rooms": states,
        }
