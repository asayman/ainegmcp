"""Three-agent rooms (Phase 2, ADR-011): `to`, round-robin, closing by all members."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ainegmcp import db
from ainegmcp.db import Database
from ainegmcp.hub import Hub
from ainegmcp.service import Limits, Service, ServiceError

A, B, C = "s-a", "s-b", "s-c"
ROOM = "design"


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
    await s.join(C, "gamma")
    await s.create_room(A, ROOM, members=["beta", "gamma"], topic="design")
    return s


async def _room(d: Database) -> db.Room:
    async with d.read() as c:
        room = await db.get_room(c, ROOM)
    assert room is not None
    return room


async def _backdate(d: Database, seconds: float) -> None:
    stamp = (datetime.now(UTC) - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%f")
    stamp = stamp[:-3] + "Z"
    async with d.transaction() as c:
        await c.execute(
            "UPDATE rooms SET turn_since = ?, created_at = ? WHERE name = ? AND turn_since IS NOT NULL",
            (stamp, stamp, ROOM),
        )
        await c.execute("UPDATE messages SET created_at = ? WHERE room = ?", (stamp, ROOM))


async def _raises(code: str, coro) -> ServiceError:  # type: ignore[no-untyped-def]
    with pytest.raises(ServiceError) as exc:
        await coro
    assert exc.value.code == code
    return exc.value


async def _last_text(svc: Service) -> str:
    hist = await svc.read_history(A, ROOM, limit=1)
    return hist["messages"][-1]["text"]


# --- room -------------------------------------------------------------------


async def test_all_three_see_the_room(svc: Service) -> None:
    """T-08: every member lists the room; the creator writes first."""
    for session, turn in ((A, True), (B, False), (C, False)):
        rooms = {r["name"]: r for r in await svc.list_rooms(session)}
        assert rooms[ROOM]["members"] == ["alpha", "beta", "gamma"]
        assert rooms[ROOM]["your_turn"] is turn


# --- turns ------------------------------------------------------------------


async def test_without_to_turn_goes_round_robin(svc: Service) -> None:
    assert (await svc.send_message(A, room=ROOM, text="one"))["next_speaker"] == "beta"
    assert (await svc.send_message(B, room=ROOM, text="two"))["next_speaker"] == "gamma"
    assert (await svc.send_message(C, room=ROOM, text="three"))["next_speaker"] == "alpha"


async def test_to_gives_the_turn(svc: Service) -> None:
    """T-09: the addressee answers before anyone else writes."""
    out = await svc.send_message(A, room=ROOM, text="gamma, what do you think?", to="gamma")
    assert out["next_speaker"] == "gamma"
    err = await _raises("NOT_YOUR_TURN", svc.send_message(B, room=ROOM, text="new topic"))
    assert err.extra["next_speaker"] == "gamma"
    await _raises("NOT_YOUR_TURN", svc.send_message(A, room=ROOM, text="also"))
    out = await svc.send_message(C, room=ROOM, text="I think X.", to="alpha")
    assert out["next_speaker"] == "alpha"


async def test_messages_carry_to(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="gamma?", to="gamma")
    await svc.send_message(C, room=ROOM, text="yes")
    got = await svc.wait_for_messages(B, room=ROOM, timeout_s=0)
    texts = [m for m in got["messages"] if m["kind"] == "text"]
    assert [(m["text"], m.get("to")) for m in texts] == [("gamma?", "gamma"), ("yes", None)]


@pytest.mark.parametrize(
    ("to", "intent"),
    [("alpha", "CONTINUE"), ("nobody", "CONTINUE"), ("beta", "ACCEPT_CLOSE")],
)
async def test_bad_to_is_invalid_argument(svc: Service, to: str, intent: str) -> None:
    await _raises("INVALID_ARGUMENT", svc.send_message(A, room=ROOM, text="x", to=to, intent=intent))


async def test_to_outsider_is_invalid(svc: Service) -> None:
    await svc.join("s-d", "delta")
    await _raises("INVALID_ARGUMENT", svc.send_message(A, room=ROOM, text="x", to="delta"))


async def test_turn_timeout_passes_to_next_member(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="beta?", to="beta")
    await _backdate(svc.db, 601)
    await svc.sweep()
    assert (await _room(svc.db)).turn_holder == "gamma"
    assert await _last_text(svc) == "beta did not reply in time. The turn passes to gamma."


async def test_two_member_room_is_unchanged(svc: Service) -> None:
    await svc.create_room(A, "pair", members=["beta"])
    out = await svc.send_message(A, room="pair", text="q", to="beta")
    assert out["next_speaker"] == "beta"
    assert (await svc.send_message(B, room="pair", text="a"))["next_speaker"] == "alpha"
    await _raises("INVALID_ARGUMENT", svc.send_message(A, room="pair", text="x", to="gamma"))


# --- closing ----------------------------------------------------------------


async def test_room_closes_when_all_others_accept(svc: Service) -> None:
    """T-10: one accept is not enough; the second closes the room."""
    await svc.send_message(A, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="X")
    out = await svc.send_message(B, room=ROOM, text="ok", intent="ACCEPT_CLOSE")
    assert (out["room_status"], out["next_speaker"]) == ("open", "gamma")
    assert (await _room(svc.db)).accepted == ["beta"]
    out = await svc.send_message(C, room=ROOM, text="bye", intent="ACCEPT_CLOSE")
    assert (out["room_status"], out["closed_reason"], out["summary"]) == ("closed", "agreed", "X")
    await _raises("ROOM_CLOSED", svc.send_message(A, room=ROOM, text="more"))


async def test_accept_skips_the_proposer(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="X", to="gamma")
    out = await svc.send_message(C, room=ROOM, text="ok", intent="ACCEPT_CLOSE")
    assert out["next_speaker"] == "beta"  # after gamma comes alpha, the proposer: skipped
    out = await svc.send_message(B, room=ROOM, text="ok", intent="ACCEPT_CLOSE")
    assert out["closed_reason"] == "agreed"


async def test_reply_after_one_accept_drops_proposal_and_accepts(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="X")
    await svc.send_message(B, room=ROOM, text="ok", intent="ACCEPT_CLOSE")
    out = await svc.send_message(C, room=ROOM, text="wait, one more thing")
    assert (out["room_status"], out["next_speaker"]) == ("open", "alpha")
    room = await _room(svc.db)
    assert (room.open_proposal_seq, room.accepted, room.rejected_proposals) == (None, [], 1)
    await _raises("NO_OPEN_PROPOSAL", svc.send_message(A, room=ROOM, text="ok", intent="ACCEPT_CLOSE"))

    # A new proposal needs beta's accept again.
    await svc.send_message(A, room=ROOM, text="now?", intent="PROPOSE_CLOSE", summary="Y")
    await svc.send_message(B, room=ROOM, text="ok", intent="ACCEPT_CLOSE")
    out = await svc.send_message(C, room=ROOM, text="ok", intent="ACCEPT_CLOSE")
    assert (out["closed_reason"], out["summary"]) == ("agreed", "Y")


async def test_silent_member_counts_as_accepting(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="X")
    await _backdate(svc.db, 601)
    await svc.sweep()
    room = await _room(svc.db)
    assert (room.status, room.turn_holder, room.accepted) == ("open", "gamma", ["beta"])
    assert await _last_text(svc) == (
        "beta did not answer the close proposal and counts as accepting. The turn passes to gamma."
    )
    out = await svc.send_message(C, room=ROOM, text="ok", intent="ACCEPT_CLOSE")
    assert out["closed_reason"] == "agreed"


async def test_all_silent_closes_accepted_by_timeout(svc: Service) -> None:
    await svc.send_message(A, room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="X")
    await _backdate(svc.db, 601)
    await svc.sweep()
    await _backdate(svc.db, 601)
    await svc.sweep()
    room = await _room(svc.db)
    assert (room.status, room.closed_reason, room.summary) == (
        "closed", "accepted_by_timeout", "X",
    )


# --- invite -----------------------------------------------------------------


async def test_invite_adds_member_last(svc: Service) -> None:
    await svc.create_room(A, "pair", members=["beta"], topic="api")
    await svc.send_message(A, room="pair", text="hello beta")
    info = await svc.invite(A, "pair", "gamma")
    assert info["members"] == ["alpha", "beta", "gamma"]
    got = await svc.wait_for_messages(C, room="pair", timeout_s=0)
    texts = [m["text"] for m in got["messages"]]
    assert "hello beta" in texts and texts[-1] == "alpha invited gamma. Topic: api."
    # beta still has alpha's message unread; then the turn goes round-robin to gamma.
    assert await svc.send_message(B, room="pair", text="hi")  # beta's turn
    assert (await svc.send_message(C, room="pair", text="hi all"))["next_speaker"] == "alpha"


async def test_invite_during_proposal_needs_new_accept(svc: Service) -> None:
    await svc.create_room(A, "pair", members=["beta"])
    await svc.send_message(A, room="pair", text="done", intent="PROPOSE_CLOSE", summary="X")
    await svc.invite(A, "pair", "gamma")
    out = await svc.send_message(B, room="pair", text="ok", intent="ACCEPT_CLOSE")
    assert (out["room_status"], out["next_speaker"]) == ("open", "gamma")


@pytest.mark.parametrize(
    ("session", "room", "agent", "code"),
    [
        (B, "pair", "gamma", "NOT_ROOM_OWNER"),
        (A, "pair", "beta", "INVALID_ARGUMENT"),
        (A, "pair", "nobody", "UNKNOWN_AGENT"),
        (A, "pair", "system", "UNKNOWN_AGENT"),
        (A, ROOM, "delta", "INVALID_ARGUMENT"),  # already 3 members
        (C, "pair", "delta", "NOT_MEMBER"),
    ],
)
async def test_invite_errors(svc: Service, session: str, room: str, agent: str, code: str) -> None:
    await svc.join("s-d", "delta")
    await svc.create_room(A, "pair", members=["beta"])
    await _raises(code, svc.invite(session, room, agent))


async def test_invite_closed_room(svc: Service) -> None:
    await svc.create_room(A, "pair", members=["beta"])
    await svc.close_room(A, "pair")
    await _raises("ROOM_CLOSED", svc.invite(A, "pair", "gamma"))
