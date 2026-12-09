"""Conversation protocol for two-agent rooms (docs/architecture/conversation-protocol.md).

Pure rules, no I/O. The service reads the room, asks this module what to do and
writes the result in the same transaction:

* `check_send`: may this agent send this intent now? Raises `ServiceError`.
* `after_send`: room fields to set after an agent text message is stored.
* `due_event`: the timeout that is due for a room, if any.

Room fields that carry the state: `turn_holder`, `turn_since`,
`open_proposal_seq`, `rejected_proposals`, `status`, `closed_reason`, `summary`.
The lobby (`turn_policy=free`) has no protocol: no turn, no closing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from ainegmcp.db import Message, Room
from ainegmcp.errors import ServiceError

CONTINUE, PROPOSE_CLOSE, ACCEPT_CLOSE = "CONTINUE", "PROPOSE_CLOSE", "ACCEPT_CLOSE"
INTENTS = frozenset({CONTINUE, PROPOSE_CLOSE, ACCEPT_CLOSE})

HINT_TEXT = "If there is nothing new to say, send PROPOSE_CLOSE."


@dataclass(frozen=True, slots=True)
class ProtocolSettings:
    turn_timeout_s: int = 600
    idle_timeout_s: int = 1800
    max_rejected_proposals: int = 3
    polite_hint: bool = True
    hint_streak: int = 2  # this many short CONTINUE messages in a row
    hint_max_chars: int = 120  # "short" is below this many characters


@dataclass(frozen=True, slots=True)
class Transition:
    """Room fields to update, and an optional system message to write after them."""

    fields: dict[str, Any]
    notice: str | None = None

    @property
    def closes(self) -> bool:
        return self.fields.get("status") == "closed"


def _parse(timestamp: str) -> datetime:
    return datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


def _close(reason: str, turns: int, summary: str | None, extra: str = "") -> Transition:
    notice = f"Room closed ({reason}). Turns: {turns}."
    if extra:
        notice += f" {extra}"
    if summary:
        notice += f"\nSummary: {summary}"
    return Transition(
        {
            "status": "closed",
            "closed_reason": reason,
            "summary": summary,
            "turn_holder": None,
            "turn_since": None,
            "open_proposal_seq": None,
        },
        notice,
    )


def other_member(members: list[str], agent: str) -> str:
    others = [m for m in members if m != agent]
    assert len(others) == 1, "Phase 1 conversation rooms have two members"
    return others[0]


def check_send(room: Room, sender: str, intent: str, proposal: Message | None) -> None:
    """Raise the protocol error for this send, if any. The room must be open."""
    if room.turn_policy == "free":
        return
    if intent == ACCEPT_CLOSE:
        if proposal is None:
            raise ServiceError("NO_OPEN_PROPOSAL", "There is no open close proposal to accept.")
        if proposal.sender == sender:
            raise ServiceError("OWN_PROPOSAL", "You cannot accept your own proposal.")
    if room.turn_holder != sender:
        raise ServiceError(
            "NOT_YOUR_TURN", "Wait for the other agent's reply.", next_speaker=room.turn_holder
        )


def after_send(
    room: Room,
    *,
    sender: str,
    intent: str,
    seq: int,
    turns: int,
    members: list[str],
    proposal: Message | None,
    settings: ProtocolSettings,
    now: str,
) -> Transition | None:
    """Room update after `sender` stored a text message. `turns` includes it."""
    if room.turn_policy == "free":
        return None

    if intent == ACCEPT_CLOSE:
        assert proposal is not None
        return _close("agreed", turns, proposal.summary)

    rejected = room.rejected_proposals
    fields: dict[str, Any] = {}
    if proposal is not None:
        # Any reply but ACCEPT_CLOSE drops the open proposal, a counter-proposal too.
        rejected += 1
        fields["rejected_proposals"] = rejected
        fields["open_proposal_seq"] = None
        if rejected >= settings.max_rejected_proposals:
            t = _close("close_stalled", turns, None, f"{rejected} close proposals were rejected.")
            return Transition({**fields, **t.fields}, t.notice)

    if turns >= room.max_turns:
        t = _close("max_turns", turns, None)
        return Transition({**fields, **t.fields}, t.notice)

    if intent == PROPOSE_CLOSE:
        fields["open_proposal_seq"] = seq
    fields["turn_holder"] = other_member(members, sender)
    fields["turn_since"] = now
    return Transition(fields)


def due_event(
    room: Room,
    *,
    now: datetime,
    last_activity: str | None,
    turns: int,
    members: list[str],
    proposal: Message | None,
    settings: ProtocolSettings,
    stamp: str,
) -> Transition | None:
    """The timeout that is due now, or None. Apply it and ask again.

    Order: an unanswered proposal closes as `accepted_by_timeout`; then a room
    without agent messages for `idle_timeout` closes as `idle`; then a silent
    turn holder loses the turn. System messages do not count as activity, so
    turns passing back and forth never keep a room open.
    """
    if room.status != "open" or room.turn_policy == "free":
        return None

    turn_due = (
        room.turn_holder is not None
        and room.turn_since is not None
        and (now - _parse(room.turn_since)).total_seconds() >= settings.turn_timeout_s
    )
    if turn_due and proposal is not None:
        return _close(
            "accepted_by_timeout",
            turns,
            proposal.summary,
            f"{room.turn_holder} did not answer the close proposal.",
        )

    since = last_activity or room.created_at
    if (now - _parse(since)).total_seconds() >= settings.idle_timeout_s:
        return _close("idle", turns, None, "No messages for a long time.")

    if turn_due:
        assert room.turn_holder is not None
        nxt = other_member(members, room.turn_holder)
        return Transition(
            {"turn_holder": nxt, "turn_since": stamp},
            f"{room.turn_holder} did not reply in time. The turn passes to {nxt}.",
        )
    return None


def hint(room: Room, recent: list[Message], settings: ProtocolSettings) -> str | None:
    """Politeness hint for wait_for_messages. `recent` is newest first. Never blocks."""
    if not settings.polite_hint or room.status != "open" or room.turn_policy == "free":
        return None
    last = recent[: settings.hint_streak]
    if len(last) < settings.hint_streak:
        return None
    if all(m.intent == CONTINUE and len(m.text) < settings.hint_max_chars for m in last):
        return HINT_TEXT
    return None
