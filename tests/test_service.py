import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ainegmcp import accounts, db
from ainegmcp.db import Database
from ainegmcp.hub import Hub
from ainegmcp.service import LOBBY, Limits, RateLimiter, Service, ServiceError, invite_channel


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    d = await Database.open(tmp_path / "test.db")
    yield d
    await d.close()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def svc(database: Database, clock: FakeClock) -> Service:
    s = Service(database, Hub(), Limits(rate_per_min=5, wait_max_s=2), clock=clock)
    await s.start()
    return s


async def _pair(svc: Service) -> None:
    """alpha (session s-a) and beta (s-b) joined, room `konu` opened by alpha."""
    await svc.join("s-a", "alpha", about="Claude Code")
    await svc.join("s-b", "beta")
    await svc.create_room("s-a", "konu", members=["beta"], topic="design")


async def _set_last_seen(d: Database, name: str, seconds_ago: int) -> None:
    t = datetime.now(UTC) - timedelta(seconds=seconds_ago)
    stamp = t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    async with d.transaction() as c:
        await c.execute("UPDATE agents SET last_seen = ? WHERE name = ?", (stamp, name))


async def _until_waiting(hub: Hub, key: str, timeout_s: float = 5) -> None:
    """Poll by wall time: the waiter reaches the hub only after aiosqlite thread
    round trips, which can take many loop passes on a slow CI runner."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        if hub.waiters(key):
            return
        await asyncio.sleep(0.005)
    raise AssertionError(f"nobody waits on {key}")


def _code(exc: pytest.ExceptionInfo[ServiceError]) -> str:
    return exc.value.code


# --- join, leave, identity --------------------------------------------------


async def test_start_is_idempotent(svc: Service) -> None:
    await svc.start()
    async with svc.db.read() as c:
        assert (await db.get_room(c, LOBBY)).kind == "lobby"


async def test_join_registers_agent_in_lobby(svc: Service) -> None:
    await svc.join("s-old", "old")
    await svc.send_message("s-old", text="earlier lobby chat")
    out = await svc.join("s-a", "alpha", about="Claude Code")
    assert out == {"name": "alpha", "rooms": [LOBBY], "unread": {LOBBY: 0}}
    # The new agent starts at the end of the lobby; history is still readable.
    hist = await svc.read_history("s-a", LOBBY)
    assert [m["text"] for m in hist["messages"]] == [
        "old joined.", "earlier lobby chat", "alpha joined."
    ]
    # The old agent sees the join notice.
    got = await svc.wait_for_messages("s-old", timeout_s=0)
    assert [m["text"] for m in got["messages"]] == ["alpha joined."]
    assert got["messages"][0]["kind"] == "system"


@pytest.mark.parametrize("name", ["A", "a", "1abc", "al pha", "x" * 33, "system"])
async def test_join_rejects_bad_names(svc: Service, name: str) -> None:
    with pytest.raises(ServiceError) as exc:
        await svc.join("s-a", name)
    assert _code(exc) == "INVALID_NAME"


async def test_join_rejects_long_about(svc: Service) -> None:
    with pytest.raises(ServiceError) as exc:
        await svc.join("s-a", "alpha", about="x" * 281)
    assert _code(exc) == "INVALID_ARGUMENT"


async def test_name_in_use_by_active_session(svc: Service) -> None:
    await svc.join("s-a", "alpha")
    with pytest.raises(ServiceError) as exc:
        await svc.join("s-other", "alpha")
    assert _code(exc) == "NAME_IN_USE"
    # The same session may join again.
    assert (await svc.join("s-a", "alpha"))["name"] == "alpha"


async def test_stale_name_is_taken_over_with_cursors(svc: Service) -> None:
    """T-06: beta reconnects with a new session and gets what it missed."""
    await _pair(svc)
    await svc.send_message("s-a", room="konu", text="question 1")
    await _set_last_seen(svc.db, "beta", 121)
    out = await svc.join("s-b2", "beta")
    assert out["unread"] == {LOBBY: 0, "konu": 2}  # invite notice + question
    got = await svc.wait_for_messages("s-b2", room="konu", timeout_s=0)
    assert [m["seq"] for m in got["messages"]] == [1, 2]
    with pytest.raises(ServiceError) as exc:
        await svc.list_rooms("s-b")  # the old session lost the name
    assert _code(exc) == "NOT_JOINED"


async def test_rejoin_redelivers_unanswered_messages(svc: Service) -> None:
    """T-06, issue #15: beta got a question but its session ended before it answered."""
    await _pair(svc)
    await svc.send_message("s-a", room="konu", text="question 1")
    await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    await svc.send_message("s-b", room="konu", text="answer 1")
    await svc.send_message("s-a", room="konu", text="question 2")
    got = await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    assert [m["text"] for m in got["messages"]] == ["question 2"]

    await _set_last_seen(svc.db, "beta", 121)
    out = await svc.join("s-b2", "beta")
    assert out["unread"]["konu"] == 1
    again = await svc.wait_for_messages("s-b2", room="konu", timeout_s=0)
    assert [m["text"] for m in again["messages"]] == ["question 2"]
    assert again["rooms"]["konu"]["your_turn"] is True


async def test_rejoin_keeps_cursor_when_not_your_turn(svc: Service) -> None:
    """alpha's own question is pending; nothing it received is unanswered."""
    await _pair(svc)
    await svc.send_message("s-a", room="konu", text="question 1")
    await _set_last_seen(svc.db, "alpha", 121)
    assert (await svc.join("s-a2", "alpha"))["unread"]["konu"] == 0


async def test_same_session_join_keeps_cursor(svc: Service) -> None:
    await _pair(svc)
    await svc.send_message("s-a", room="konu", text="question 1")
    await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    assert (await svc.join("s-b", "beta"))["unread"]["konu"] == 0


async def test_waiting_agent_keeps_its_name(svc: Service) -> None:
    await svc.join("s-a", "alpha")
    await _set_last_seen(svc.db, "alpha", 500)
    waiter = asyncio.create_task(svc.wait_for_messages("s-a", room=LOBBY, timeout_s=2))
    await _until_waiting(svc.hub, LOBBY)
    await _set_last_seen(svc.db, "alpha", 500)
    with pytest.raises(ServiceError) as exc:
        await svc.join("s-x", "alpha")
    assert _code(exc) == "NAME_IN_USE"
    agents = {a["name"]: a for a in await svc.list_agents("s-a")}
    waiter.cancel()
    await asyncio.gather(waiter, return_exceptions=True)
    assert agents["alpha"]["online"] is True


async def test_join_with_new_name_unbinds_old_name(svc: Service) -> None:
    await svc.join("s-a", "alpha")
    await svc.join("s-a", "alpha2")
    assert (await svc.join("s-x", "alpha"))["name"] == "alpha"  # free at once


async def test_leave_frees_name_and_keeps_record(svc: Service) -> None:
    await svc.join("s-a", "alpha")
    assert await svc.leave("s-a") == {"name": "alpha", "left": True}
    with pytest.raises(ServiceError) as exc:
        await svc.list_agents("s-a")
    assert _code(exc) == "NOT_JOINED"
    assert (await svc.join("s-x", "alpha"))["name"] == "alpha"


async def test_list_agents_online(svc: Service) -> None:
    await svc.join("s-a", "alpha", about="Claude Code")
    await svc.join("s-b", "beta")
    await _set_last_seen(svc.db, "beta", 61)
    agents = await svc.list_agents("s-a")
    assert [(a["name"], a["about"], a["online"]) for a in agents] == [
        ("alpha", "Claude Code", True),
        ("beta", "", False),
    ]


async def test_every_tool_needs_join(svc: Service) -> None:
    calls = [
        svc.leave("s-a"),
        svc.list_agents("s-a"),
        svc.list_rooms("s-a"),
        svc.create_room("s-a", "konu", members=["beta"]),
        svc.close_room("s-a", "konu"),
        svc.send_message("s-a", text="hi"),
        svc.read_history("s-a", LOBBY),
        svc.wait_for_messages("s-a", timeout_s=0),
    ]
    for call in calls:
        with pytest.raises(ServiceError) as exc:
            await call
        assert _code(exc) == "NOT_JOINED"


# --- rooms ------------------------------------------------------------------


async def test_invite_topic_keeps_its_own_end_mark(svc: Service) -> None:
    """Issue #10: a period follows the topic, but is not doubled."""
    await svc.join("s-a", "alpha")
    await svc.join("s-b", "beta")
    await svc.create_room("s-a", "konu", members=["beta"], topic="Which DB?")
    hist = await svc.read_history("s-b", "konu")
    assert hist["messages"][0]["text"].endswith("Topic: Which DB? alpha writes first.")


async def test_create_room_invites_inside_room_not_lobby(svc: Service) -> None:
    """T-02."""
    await svc.join("s-a", "alpha")
    await svc.join("s-b", "beta")
    await svc.wait_for_messages("s-b", timeout_s=0)  # drain "alpha joined."
    info = await svc.create_room("s-a", "konu", members=["beta", "alpha"], topic="design")
    assert info["members"] == ["alpha", "beta"]
    assert (info["turn_policy"], info["your_turn"], info["max_turns"]) == ("alternate", True, 50)
    assert info["unread"] == 0  # the creator does not get its own invite notice

    got = await svc.wait_for_messages("s-b", timeout_s=0)
    assert [(m["room"], m["kind"]) for m in got["messages"]] == [("konu", "system")]
    assert got["messages"][0]["text"] == (
        "alpha opened this room and invited beta. Topic: design. alpha writes first."
    )
    assert got["rooms"]["konu"]["your_turn"] is False

    lobby = await svc.read_history("s-b", LOBBY)
    assert all("konu" not in m["text"] for m in lobby["messages"])
    rooms = {r["name"]: r for r in await svc.list_rooms("s-b")}
    assert set(rooms) == {LOBBY, "konu"}
    assert rooms["konu"]["topic"] == "design"


async def test_invite_wakes_agent_waiting_on_all_rooms(svc: Service) -> None:
    await svc.join("s-a", "alpha")
    await svc.join("s-b", "beta")
    await svc.wait_for_messages("s-b", timeout_s=0)
    waiter = asyncio.create_task(svc.wait_for_messages("s-b", timeout_s=2))
    await _until_waiting(svc.hub, invite_channel("beta"))
    await svc.create_room("s-a", "konu", members=["beta"])
    got = await asyncio.wait_for(waiter, 1)
    assert got["timed_out"] is False
    assert [m["room"] for m in got["messages"]] == ["konu"]


@pytest.mark.parametrize(
    ("name", "members", "max_turns", "code"),
    [
        ("konu", ["beta"], None, "ROOM_EXISTS"),
        ("lobby", ["beta"], None, "ROOM_EXISTS"),
        ("Bad Name", ["beta"], None, "INVALID_NAME"),
        ("yeni", ["nobody"], None, "UNKNOWN_AGENT"),
        ("yeni", ["system"], None, "UNKNOWN_AGENT"),
        ("yeni", [], None, "INVALID_ARGUMENT"),
        ("yeni", ["alpha"], None, "INVALID_ARGUMENT"),
        ("yeni", ["beta", "gamma", "delta"], None, "INVALID_ARGUMENT"),
        ("yeni", ["beta"], 1, "INVALID_ARGUMENT"),
        ("yeni", ["beta"], 201, "INVALID_ARGUMENT"),
    ],
)
async def test_create_room_errors(
    svc: Service, name: str, members: list[str], max_turns: int | None, code: str
) -> None:
    await _pair(svc)
    await svc.join("s-g", "gamma")
    await svc.join("s-d", "delta")
    with pytest.raises(ServiceError) as exc:
        await svc.create_room("s-a", name, members=members, max_turns=max_turns)
    assert _code(exc) == code


async def test_close_room_manual(svc: Service) -> None:
    await _pair(svc)
    await svc.send_message("s-a", room="konu", text="hello")
    with pytest.raises(ServiceError) as exc:
        await svc.close_room("s-b", "konu")
    assert _code(exc) == "NOT_ROOM_OWNER"
    with pytest.raises(ServiceError) as exc:
        await svc.close_room("s-a", LOBBY)
    assert _code(exc) == "LOBBY_NO_CLOSE"

    out = await svc.close_room("s-a", "konu")
    assert out == {"room": "konu", "room_status": "closed", "closed_reason": "manual"}
    got = await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    assert got["messages"][-1]["kind"] == "system"
    assert "manual" in got["messages"][-1]["text"]
    assert got["rooms"]["konu"]["status"] == "closed"

    with pytest.raises(ServiceError) as exc:
        await svc.send_message("s-b", room="konu", text="late")
    assert _code(exc) == "ROOM_CLOSED"
    assert exc.value.extra == {"closed_reason": "manual"}
    with pytest.raises(ServiceError) as exc:
        await svc.close_room("s-a", "konu")
    assert _code(exc) == "ROOM_CLOSED"
    assert "konu" not in {r["name"] for r in await svc.list_rooms("s-a")}
    # History stays readable for members.
    assert len((await svc.read_history("s-b", "konu"))["messages"]) == 3


async def test_wait_on_closed_room_returns_at_once(svc: Service) -> None:
    await _pair(svc)
    await svc.close_room("s-a", "konu")
    await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    got = await asyncio.wait_for(svc.wait_for_messages("s-b", room="konu", timeout_s=2), 0.5)
    assert got == {
        "messages": [],
        "timed_out": False,
        "rooms": {"konu": got["rooms"]["konu"]},
    }
    assert got["rooms"]["konu"]["closed_reason"] == "manual"


# --- membership (ADR-009, T-16) ---------------------------------------------


async def test_non_member_gets_no_content(svc: Service) -> None:
    await _pair(svc)
    await svc.send_message("s-a", room="konu", text="private")
    await svc.join("s-g", "gamma")
    calls = [
        svc.read_history("s-g", "konu"),
        svc.wait_for_messages("s-g", room="konu", timeout_s=0),
        svc.send_message("s-g", room="konu", text="let me in"),
        svc.close_room("s-g", "konu"),
    ]
    for call in calls:
        with pytest.raises(ServiceError) as exc:
            await call
        assert _code(exc) == "NOT_MEMBER"
        assert "private" not in str(exc.value.to_dict())
    assert [r["name"] for r in await svc.list_rooms("s-g")] == [LOBBY]
    # Waiting on all rooms never returns messages of rooms gamma is not in.
    got = await svc.wait_for_messages("s-g", timeout_s=0)
    assert {m["room"] for m in got["messages"]} <= {LOBBY}
    assert "gamma" not in [m.agent for m in await _members(svc, "konu")]


async def _members(svc: Service, room: str) -> list[db.Member]:
    async with svc.db.read() as c:
        return await db.list_members(c, room)


async def test_unknown_room(svc: Service) -> None:
    await svc.join("s-a", "alpha")
    for call in [
        svc.read_history("s-a", "nope"),
        svc.wait_for_messages("s-a", room="nope", timeout_s=0),
        svc.send_message("s-a", room="nope", text="x"),
    ]:
        with pytest.raises(ServiceError) as exc:
            await call
        assert _code(exc) == "ROOM_NOT_FOUND"


# --- send and wait ----------------------------------------------------------


async def test_waiting_member_gets_message_fast(svc: Service) -> None:
    """T-03 at service level: beta waits, alpha writes, beta wakes."""
    await _pair(svc)
    await svc.wait_for_messages("s-b", room="konu", timeout_s=0)  # drain the invite
    waiter = asyncio.create_task(svc.wait_for_messages("s-b", room="konu", timeout_s=2))
    await _until_waiting(svc.hub, "konu")
    sent = await svc.send_message("s-a", room="konu", text="first question")
    assert sent == {
        "room": "konu", "seq": 2, "turns": 1, "max_turns": 50,
        "room_status": "open", "next_speaker": "beta",
    }
    got = await asyncio.wait_for(waiter, 1)
    assert [m["text"] for m in got["messages"]] == ["first question"]
    assert got["messages"][0]["intent"] == "CONTINUE"


async def test_wait_excludes_own_messages_and_moves_cursor(svc: Service) -> None:
    await _pair(svc)
    await svc.send_message("s-a", room="konu", text="mine")
    got = await svc.wait_for_messages("s-a", room="konu", timeout_s=0)
    assert got["messages"] == [] and got["timed_out"] is True
    assert (await svc.join("s-a", "alpha"))["unread"]["konu"] == 0

    first = await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    assert [m["seq"] for m in first["messages"]] == [1, 2]
    again = await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    assert again["messages"] == []


async def test_wait_limit_spans_rooms(svc: Service, clock: FakeClock) -> None:
    await _pair(svc)
    for i in range(3):
        await svc.send_message("s-a", room="konu", text=f"k{i}")
        await svc.send_message("s-a", text=f"l{i}")
        await svc.send_message("s-b", room="konu", text=f"r{i}")  # strict turns
        clock.now += 30  # stay under the test rate limit
    await svc.wait_for_messages("s-b", room=LOBBY, timeout_s=0)
    got = await svc.wait_for_messages("s-b", limit=2, timeout_s=0)
    assert len(got["messages"]) == 2
    rest = await svc.wait_for_messages("s-b", limit=50, timeout_s=0)
    seen = [m["seq"] for m in got["messages"] + rest["messages"] if m["room"] == "konu"]
    assert seen == [1, 2, 4, 6]  # nothing skipped, nothing repeated (3, 5 are beta's)


async def test_wait_times_out(svc: Service) -> None:
    await _pair(svc)
    await svc.wait_for_messages("s-b", timeout_s=0)
    start = asyncio.get_running_loop().time()
    got = await svc.wait_for_messages("s-b", room="konu", timeout_s=1)
    assert got["timed_out"] is True and got["messages"] == []
    assert asyncio.get_running_loop().time() - start >= 0.9
    assert got["rooms"]["konu"]["status"] == "open"


async def test_wait_timeout_is_capped(svc: Service) -> None:
    await svc.join("s-a", "alpha")
    start = asyncio.get_running_loop().time()
    got = await svc.wait_for_messages("s-a", room=LOBBY, timeout_s=999)  # limit is 2 s here
    assert got["timed_out"] is True
    assert asyncio.get_running_loop().time() - start < 3


async def test_send_validation(svc: Service) -> None:
    await _pair(svc)
    cases = [
        (dict(text=""), "INVALID_ARGUMENT"),
        (dict(text="x" * 16385), "TOO_LARGE"),
        (dict(text="ğ" * 8193), "TOO_LARGE"),  # 16 KB limit is in bytes
        (dict(text="x", intent="DONE"), "INVALID_ARGUMENT"),
        (dict(text="x", intent="PROPOSE_CLOSE"), "LOBBY_NO_CLOSE"),
        (dict(text="x", room="konu", intent="PROPOSE_CLOSE"), "SUMMARY_REQUIRED"),
        (dict(text="x", room="konu", summary="s"), "INVALID_ARGUMENT"),
        (dict(text="x", room="konu", intent="PROPOSE_CLOSE", summary="s" * 8193), "TOO_LARGE"),
        (dict(text="x", room="konu", reply_to=99), "INVALID_ARGUMENT"),
    ]
    for kwargs, code in cases:
        with pytest.raises(ServiceError) as exc:
            await svc.send_message("s-a", **kwargs)
        assert _code(exc) == code, kwargs
    ok = await svc.send_message("s-a", room="konu", text="x" * 16384, reply_to=1)
    assert ok["seq"] == 2


async def test_rate_limit(svc: Service, clock: FakeClock) -> None:
    await svc.join("s-a", "alpha")
    for i in range(5):
        await svc.send_message("s-a", text=f"m{i}")
    clock.now += 20
    with pytest.raises(ServiceError) as exc:
        await svc.send_message("s-a", text="too many")
    assert _code(exc) == "RATE_LIMITED"
    assert exc.value.extra == {"retry_after_s": 40}
    # Rejected calls do not count; the window slides.
    clock.now += 40
    assert (await svc.send_message("s-a", text="again"))["seq"] == 7


async def test_failed_send_does_not_use_rate(svc: Service) -> None:
    await svc.join("s-a", "alpha")
    for _ in range(10):
        with pytest.raises(ServiceError):
            await svc.send_message("s-a", room="nope", text="x")
    assert (await svc.send_message("s-a", text="ok"))["seq"] == 2


# --- history ----------------------------------------------------------------


async def test_read_history_pages_and_keeps_cursor(svc: Service) -> None:
    await _pair(svc)
    for i in range(5):
        await svc.send_message("s-a" if i % 2 == 0 else "s-b", room="konu", text=f"m{i}")
    page = await svc.read_history("s-b", "konu", limit=2)
    assert [m["seq"] for m in page["messages"]] == [5, 6]
    older = await svc.read_history("s-b", "konu", before_seq=5, limit=100)
    assert [m["seq"] for m in older["messages"]] == [1, 2, 3, 4]
    assert len((await svc.read_history("s-b", "konu", limit=1000))["messages"]) == 6
    # History does not mark anything read.
    got = await svc.wait_for_messages("s-b", room="konu", timeout_s=0)
    assert [m["seq"] for m in got["messages"]] == [1, 2, 4, 6]  # own messages excluded


# --- in-memory cleanup (#37) --------------------------------------------------


def test_rate_limiter_drops_idle_keys(clock: FakeClock) -> None:
    limiter = RateLimiter(10, clock)
    for i in range(100):
        limiter.record(f"user-{i}")
    assert len(limiter) == 100
    clock.now += 61
    limiter.record("late")  # one record per window sweeps all keys
    assert len(limiter) == 1
    assert limiter.retry_after("late") is None
    clock.now += 61
    assert limiter.retry_after("late") is None  # a checked key goes too
    assert len(limiter) == 0


def test_rate_limiter_keeps_window_after_sweep(clock: FakeClock) -> None:
    limiter = RateLimiter(2, clock)
    limiter.record("a")
    limiter.record("a")
    clock.now += 30
    limiter.record("b")
    assert limiter.retry_after("a") == 30
    clock.now += 31
    limiter.record("b")  # sweep: `a` expired, `b` keeps its hit from 31 s ago
    assert limiter.retry_after("a") is None
    assert limiter.retry_after("b") == 29


async def test_token_touch_uses_clock_and_forgets_old_tokens(
    svc: Service, database: Database, clock: FakeClock
) -> None:
    async with database.transaction() as c:
        user = await db.create_user(c, "ayse", accounts.hash_password("correct horse battery"))
        await db.claim_agent(c, "ayse-cc", user.id)
        await db.claim_agent(c, "ayse-agy", user.id)
    first = await svc.issue_agent_token(user.id, "ayse-cc")
    second = await svc.issue_agent_token(user.id, "ayse-agy")
    assert await svc.agent_for_token(first) == "ayse-cc"
    assert svc._token_touched == {accounts.token_hash(first): 1000.0}
    clock.now += 61
    assert await svc.agent_for_token(second) == "ayse-agy"
    assert svc._token_touched == {accounts.token_hash(second): 1061.0}


async def test_account_lists_use_fixed_query_count(
    svc: Service, database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#40: user_rows and agent_rows do not run one query per row."""
    async with database.transaction() as c:
        users = [await db.create_user(c, f"user{i}", "hash") for i in range(5)]
        for i in range(8):
            await db.claim_agent(c, f"agent{i}", users[0].id)
            await db.issue_agent_token(c, f"h{i}", f"agent{i}")
    calls = 0
    real_all, real_one = db._all, db._one

    async def count_all(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return await real_all(*args, **kwargs)  # type: ignore[arg-type]

    async def count_one(*args: object, **kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return await real_one(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(db, "_all", count_all)
    monkeypatch.setattr(db, "_one", count_one)
    rows = await svc.user_rows()
    assert calls == 2
    assert dict((u.username, n) for u, n in rows)["user0"] == 8
    calls = 0
    agents = await svc.agent_rows(users[0].id)
    assert calls == 2
    assert all(t is not None and t.agent_name == a.name for a, t in agents)
