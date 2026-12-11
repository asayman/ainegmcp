"""Conversation protocol (Phase 1, task 6): turns, intents, timeouts, hint."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ainegmcp import db
from ainegmcp.db import Database
from ainegmcp.hub import Hub
from ainegmcp.protocol import HINT_TEXT, ProtocolSettings
from ainegmcp.service import LOBBY, Limits, Service, ServiceError

A, B = "s-a", "s-b"
ROOM = "konu"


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
async def svc(database: Database) -> Service:
    s = Service(database, Hub(), Limits(rate_per_min=100, wait_max_s=2), clock=FakeClock())
    await s.start()
    await s.join(A, "alpha")
    await s.join(B, "beta")
    await s.create_room(A, ROOM, members=["beta"], topic="design")
    return s


def _ago(seconds: float) -> str:
    t = datetime.now(UTC) - timedelta(seconds=seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


async def _backdate(d: Database, seconds: float, room: str = ROOM) -> None:
    """Move the room's clock back: turn start, room creation and every message."""
    async with d.transaction() as c:
        stamp = _ago(seconds)
        await c.execute(
            "UPDATE rooms SET turn_since = ?, created_at = ? WHERE name = ? AND turn_since IS NOT NULL",
            (stamp, stamp, room),
        )
        await c.execute("UPDATE messages SET created_at = ? WHERE room = ?", (stamp, room))


async def _room(d: Database) -> db.Room:
    async with d.read() as c:
        room = await db.get_room(c, ROOM)
    assert room is not None
    return room


async def _texts(svc: Service, session: str = A) -> list[str]:
    hist = await svc.read_history(session, ROOM, limit=100)
    return [m["text"] for m in hist["messages"]]


async def _raises(code: str, coro) -> ServiceError:  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as exc:
        await coro
    assert exc.value.code == code
    return exc.value


# --- turn order -------------------------------------------------------------


async def test_out_of_turn_send_is_rejected(svc: Service) -> None:
    err = await _raises("NOT_YOUR_TURN", svc.send_message(B, room=ROOM, text="me first"))
    assert err.extra == {"next_speaker": "alpha"}
    sent = await svc.send_message(A, room=ROOM, text="question")
    assert sent["next_speaker"] == "beta"
    await _raises("NOT_YOUR_TURN", svc.send_message(A, room=ROOM, text="and another"))
    sent = await svc.send_message(B, room=ROOM, text="answer")
    assert sent["next_speaker"] == "alpha"


async def test_lobby_has_no_turns(svc: Service) -> None:
    for _ in range(3):
        out = await svc.send_message(A, text="hi")
        assert out["next_speaker"] is None and out["room_status"] == "open"


async def test_wait_reports_your_turn(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="question")
    got = await svc.wait_for_messages(B, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["your_turn"] is True
    got = await svc.wait_for_messages(A, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["your_turn"] is False


# --- intents ----------------------------------------------------------------


async def test_answer_does_not_close(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="How do we do X?")
    out = await svc.send_message(B, room=ROOM, text="Like this. Done from my side.")
    assert out["room_status"] == "open"


async def test_propose_and_accept_closes(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="How do we do X?")
    await svc.send_message(B, room=ROOM, text="Like this.")
    prop = await svc.send_message(
        A, room=ROOM, text="Clear, thanks.", intent="PROPOSE_CLOSE", summary="X: like this."
    )
    assert prop["room_status"] == "open" and prop["next_speaker"] == "beta"

    got = await svc.wait_for_messages(B, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["close_proposal"] == {
        "seq": prop["seq"], "sender": "alpha", "summary": "X: like this.",
    }

    out = await svc.send_message(B, room=ROOM, text="You are welcome.", intent="ACCEPT_CLOSE")
    assert out["room_status"] == "closed"
    assert out["closed_reason"] == "agreed" and out["summary"] == "X: like this."
    assert out["next_speaker"] is None

    room = await _room(svc.db)
    assert (room.status, room.closed_reason, room.summary) == ("closed", "agreed", "X: like this.")
    assert room.open_proposal_seq is None
    last = (await _texts(svc))[-1]
    assert last.startswith("Room closed (agreed). Turns: 4.") and "X: like this." in last


async def test_send_after_accept_is_room_closed(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="q", intent="PROPOSE_CLOSE", summary="s")
    await svc.send_message(B, room=ROOM, text="bye", intent="ACCEPT_CLOSE")
    for session in (A, B):
        err = await _raises("ROOM_CLOSED", svc.send_message(session, room=ROOM, text="thanks!"))
        assert err.extra == {"closed_reason": "agreed"}


async def test_closing_notice_reaches_both_agents(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="q", intent="PROPOSE_CLOSE", summary="s")
    await svc.send_message(B, room=ROOM, text="bye", intent="ACCEPT_CLOSE")
    for session in (A, B):
        got = await svc.wait_for_messages(session, room=ROOM, timeout_s=2)
        assert got["messages"][-1]["kind"] == "system"
        state = got["rooms"][ROOM]
        assert (state["status"], state["closed_reason"], state["summary"]) == (
            "closed", "agreed", "s",
        )


async def test_accept_errors(svc: Service) -> None:
    await _raises("NO_OPEN_PROPOSAL", svc.send_message(A, room=ROOM, text="ok", intent="ACCEPT_CLOSE"))
    await svc.send_message(A, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="s")
    await _raises("OWN_PROPOSAL", svc.send_message(A, room=ROOM, text="ok", intent="ACCEPT_CLOSE"))
    await _raises("LOBBY_NO_CLOSE", svc.send_message(A, text="ok", intent="ACCEPT_CLOSE"))


async def test_continue_rejects_proposal(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="done?", intent="PROPOSE_CLOSE", summary="s")
    await svc.send_message(B, room=ROOM, text="Wait, one more question: Y?")
    room = await _room(svc.db)
    assert room.status == "open" and room.open_proposal_seq is None
    assert room.rejected_proposals == 1
    await _raises("NO_OPEN_PROPOSAL", svc.send_message(A, room=ROOM, text="ok", intent="ACCEPT_CLOSE"))


async def test_counter_proposal_replaces_and_counts(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="mine")
    out = await svc.send_message(B, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="better")
    room = await _room(svc.db)
    assert room.open_proposal_seq == out["seq"] and room.rejected_proposals == 1
    closed = await svc.send_message(A, room=ROOM, text="ok", intent="ACCEPT_CLOSE")
    assert closed["summary"] == "better"


async def test_three_rejections_close_stalled(svc: Service) -> None:
    for i in range(3):
        await svc.send_message(A, room=ROOM, text=f"done {i}", intent="PROPOSE_CLOSE", summary="s")
        out = await svc.send_message(B, room=ROOM, text=f"no, {i}")
    assert out["room_status"] == "closed" and out["closed_reason"] == "close_stalled"
    room = await _room(svc.db)
    assert room.rejected_proposals == 3 and room.summary is None
    assert "3 close proposals were rejected" in (await _texts(svc))[-1]


async def test_rejected_limit_is_configurable(database: Database) -> None:
    s = Service(
        database, Hub(), Limits(protocol=ProtocolSettings(max_rejected_proposals=1)),
        clock=FakeClock(),
    )
    await s.start()
    await s.join(A, "alpha")
    await s.join(B, "beta")
    await s.create_room(A, ROOM, members=["beta"])
    await s.send_message(A, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="s")
    out = await s.send_message(B, room=ROOM, text="no")
    assert out["closed_reason"] == "close_stalled"


async def test_max_turns_closes(svc: Service) -> None:
    await svc.create_room(A, "short", members=["beta"], max_turns=2)
    await svc.send_message(A, room="short", text="one")
    out = await svc.send_message(B, room="short", text="two")
    assert out["room_status"] == "closed" and out["closed_reason"] == "max_turns"
    await _raises("ROOM_CLOSED", svc.send_message(A, room="short", text="three"))


async def test_accept_on_last_turn_is_agreed(svc: Service) -> None:
    await svc.create_room(A, "short", members=["beta"], max_turns=2)
    await svc.send_message(A, room="short", text="done", intent="PROPOSE_CLOSE", summary="s")
    out = await svc.send_message(B, room="short", text="ok", intent="ACCEPT_CLOSE")
    assert out["closed_reason"] == "agreed"


# --- timeouts ---------------------------------------------------------------


async def test_turn_timeout_passes_turn(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="question")
    await _backdate(svc.db, 601)
    assert await svc.sweep() == [ROOM]
    room = await _room(svc.db)
    assert room.status == "open" and room.turn_holder == "alpha"
    assert (await _texts(svc))[-1] == "beta did not reply in time. The turn passes to alpha."
    out = await svc.send_message(A, room=ROOM, text="are you there?")
    assert out["next_speaker"] == "beta"


async def test_turn_timeout_applies_without_sweeper(svc: Service) -> None:
    """A tool call applies the due timeout itself, before its own checks."""
    await svc.send_message(A, room=ROOM, text="question")
    await _backdate(svc.db, 601)
    out = await svc.send_message(A, room=ROOM, text="are you there?")
    assert out["next_speaker"] == "beta"


async def test_turn_not_due_yet(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="question")
    await _backdate(svc.db, 599)
    assert await svc.sweep() == []
    assert (await _room(svc.db)).turn_holder == "beta"


async def test_unanswered_proposal_closes_accepted_by_timeout(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="thanks", intent="PROPOSE_CLOSE", summary="result")
    await _backdate(svc.db, 601)
    await svc.sweep()
    room = await _room(svc.db)
    assert (room.status, room.closed_reason, room.summary) == (
        "closed", "accepted_by_timeout", "result",
    )


async def test_idle_timeout_closes(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="question")
    await _backdate(svc.db, 1801)
    await svc.sweep()
    room = await _room(svc.db)
    assert (room.status, room.closed_reason) == ("closed", "idle")


async def test_turn_passes_do_not_keep_room_alive(svc: Service) -> None:
    """System notices are not activity: a silent room still closes as idle."""
    await svc.send_message(A, room=ROOM, text="question")
    await _backdate(svc.db, 601)
    await svc.sweep()  # turn passes, system notice written now
    async with svc.db.transaction() as c:
        stamp = _ago(1801)
        await c.execute(
            "UPDATE messages SET created_at = ? WHERE room = ? AND kind = 'text'", (stamp, ROOM)
        )
        await c.execute("UPDATE rooms SET created_at = ? WHERE name = ?", (stamp, ROOM))
    await svc.sweep()
    assert (await _room(svc.db)).closed_reason == "idle"


async def test_sweep_wakes_waiter(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="question")
    await svc.wait_for_messages(A, room=ROOM, timeout_s=0)  # drain
    await _backdate(svc.db, 601)
    # The waiter settles the room on its first pass and sees the notice at once.
    got = await asyncio.wait_for(svc.wait_for_messages(A, room=ROOM, timeout_s=2), 1)
    assert got["rooms"][ROOM]["your_turn"] is True
    assert got["messages"][-1]["kind"] == "system"


async def test_lobby_never_times_out(svc: Service) -> None:
    await svc.send_message(A, text="hello")
    await _backdate(svc.db, 99999, room=LOBBY)
    async with svc.db.transaction() as c:
        await c.execute("UPDATE messages SET created_at = ? WHERE room = ?", (_ago(99999), LOBBY))
    await svc.sweep()
    async with svc.db.read() as c:
        assert (await db.get_room(c, LOBBY)).status == "open"


async def test_run_sweeper_closes_rooms(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="q", intent="PROPOSE_CLOSE", summary="s")
    await _backdate(svc.db, 601)
    task = asyncio.create_task(svc.run_sweeper(interval_s=0.01))
    try:
        for _ in range(100):
            if (await _room(svc.db)).status == "closed":
                break
            await asyncio.sleep(0.01)
    finally:
        task.cancel()
    assert (await _room(svc.db)).closed_reason == "accepted_by_timeout"


# --- politeness hint --------------------------------------------------------


async def test_hint_after_two_short_continue(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="Thanks a lot!")
    got = await svc.wait_for_messages(B, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["hint"] is None
    await svc.send_message(B, room=ROOM, text="You're welcome!")
    got = await svc.wait_for_messages(A, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["hint"] == HINT_TEXT
    # The hint never blocks: a CONTINUE still goes through.
    out = await svc.send_message(A, room=ROOM, text="Bye!")
    assert out["room_status"] == "open"


async def test_no_hint_for_long_messages(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="short")
    await svc.send_message(B, room=ROOM, text="x" * 120)
    got = await svc.wait_for_messages(A, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["hint"] is None


async def test_hint_can_be_turned_off(database: Database) -> None:
    s = Service(
        database, Hub(), Limits(protocol=ProtocolSettings(polite_hint=False)), clock=FakeClock()
    )
    await s.start()
    await s.join(A, "alpha")
    await s.join(B, "beta")
    await s.create_room(A, ROOM, members=["beta"])
    await s.send_message(A, room=ROOM, text="hi")
    await s.send_message(B, room=ROOM, text="hi")
    got = await s.wait_for_messages(A, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["hint"] is None


# --- limit warnings (issue #17) ----------------------------------------------


def _long(i: int) -> str:
    return f"point {i} " + "x" * 200  # long enough to keep the politeness hint out


async def test_warning_before_max_turns(database: Database) -> None:
    s = Service(database, Hub(), Limits(rate_per_min=100), clock=FakeClock())
    await s.start()
    await s.join(A, "alpha")
    await s.join(B, "beta")
    await s.create_room(A, ROOM, members=["beta"], max_turns=10)
    who = [A, B]
    for i in range(4):  # 4 turns, 6 left: no warning yet
        await s.send_message(who[i % 2], room=ROOM, text=_long(i))
    got = await s.wait_for_messages(A, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["hint"] is None
    await s.send_message(A, room=ROOM, text=_long(4))  # 5 left
    got = await s.wait_for_messages(B, room=ROOM, timeout_s=0)
    hint = got["rooms"][ROOM]["hint"]
    assert hint is not None and "after 5 more messages" in hint and "max_turns" in hint
    for i in range(5, 9):
        await s.send_message(who[i % 2], room=ROOM, text=_long(i))
    got = await s.wait_for_messages(B, room=ROOM, timeout_s=0)
    assert "after 1 more message " in got["rooms"][ROOM]["hint"]


async def test_max_turns_warning_can_be_turned_off(database: Database) -> None:
    limits = Limits(rate_per_min=100, protocol=ProtocolSettings(max_turns_warning=0))
    s = Service(database, Hub(), limits, clock=FakeClock())
    await s.start()
    await s.join(A, "alpha")
    await s.join(B, "beta")
    await s.create_room(A, ROOM, members=["beta"], max_turns=3)
    await s.send_message(A, room=ROOM, text=_long(0))
    await s.send_message(B, room=ROOM, text=_long(1))
    got = await s.wait_for_messages(A, room=ROOM, timeout_s=0)
    assert got["rooms"][ROOM]["hint"] is None


async def test_warning_before_close_stalled(svc: Service) -> None:
    # Default limit 3: after the 2nd dropped proposal both agents are told.
    for n in range(2):
        await svc.send_message(A, room=ROOM, intent="PROPOSE_CLOSE", summary="s", text=_long(n))
        got = await svc.wait_for_messages(B, room=ROOM, timeout_s=0)
        assert got["rooms"][ROOM]["hint"] is None
        await svc.send_message(B, room=ROOM, text=_long(n))  # drops the proposal
    for agent in (A, B):
        got = await svc.wait_for_messages(agent, room=ROOM, timeout_s=0)
        hint = got["rooms"][ROOM]["hint"]
        assert hint is not None and "close_stalled" in hint and "without a summary" in hint
    await svc.send_message(A, room=ROOM, intent="PROPOSE_CLOSE", summary="s", text=_long(9))
    got = await svc.wait_for_messages(B, room=ROOM, timeout_s=0)
    assert "close_stalled" in got["rooms"][ROOM]["hint"]  # the open proposal is the last chance


async def test_limit_warning_comes_before_politeness_hint(database: Database) -> None:
    s = Service(database, Hub(), Limits(rate_per_min=100), clock=FakeClock())
    await s.start()
    await s.join(A, "alpha")
    await s.join(B, "beta")
    await s.create_room(A, ROOM, members=["beta"], max_turns=4)
    await s.send_message(A, room=ROOM, text="ok")
    await s.send_message(B, room=ROOM, text="ok")
    got = await s.wait_for_messages(A, room=ROOM, timeout_s=0)
    hint = got["rooms"][ROOM]["hint"]
    assert hint.startswith("The room closes after 2 more messages") and hint.endswith(HINT_TEXT)


# --- concurrency ------------------------------------------------------------


async def test_concurrent_sends_one_wins(svc: Service) -> None:
    """Two writes with one turn: the turn check and insert are one transaction."""
    results = await asyncio.gather(
        svc.send_message(A, room=ROOM, text="a1"),
        svc.send_message(A, room=ROOM, text="a2"),
        return_exceptions=True,
    )
    errors = [r for r in results if isinstance(r, ServiceError)]
    assert len(errors) == 1 and errors[0].code == "NOT_YOUR_TURN"
