"""Conversation protocol for rooms of two or three agents.

See docs/architecture/conversation-protocol.md and ADR-011.

Pure rules, no I/O. The service reads the room, asks this module what to do and
writes the result in the same transaction:

* `check_send`: may this agent send this intent now? Raises `ServiceError`.
* `after_send`: room fields to set after an agent text message is stored.
* `due_event`: the timeout that is due for a room, if any.

Room fields that carry the state: `turn_holder`, `turn_since`,
`open_proposal_seq`, `accepted_by`, `rejected_proposals`, `status`,
`closed_reason`, `summary`.

Turns (ADR-011): a message with `to` gives the turn to that member; without
`to` the turn goes round-robin to the next member in member order. A close
proposal needs an ACCEPT_CLOSE from every member but the proposer.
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
    max_turns_warning: int = 5  # warn this many turns before max_turns; 0 = off (issue #17)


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
            "accepted_by": None,
        },
        notice,
    )


def next_member(members: list[str], after: str, *, among: list[str] | None = None) -> str | None:
    """The member after `after` in member order, wrapping around; never `after` itself.

    With `among`, only those members count. None when nobody is left.
    """
    pool = set(members if among is None else among) - {after}
    if after in members:
        i = members.index(after)
        ordered = members[i + 1 :] + members[: i + 1]
    else:
        ordered = members
    return next((m for m in ordered if m in pool), None)


def pending_accepts(members: list[str], proposer: str, accepted: list[str]) -> list[str]:
    """Members that still have to accept the proposal, in member order."""
    return [m for m in members if m != proposer and m not in accepted]


def check_send(
    room: Room,
    sender: str,
    intent: str,
    proposal: Message | None,
    *,
    to: str | None = None,
    members: list[str] | None = None,
) -> None:
    """Raise the protocol error for this send, if any. The room must be open."""
    if to is not None:
        if to == sender:
            raise ServiceError("INVALID_ARGUMENT", "to cannot be yourself.")
        if members is not None and to not in members:
            raise ServiceError("INVALID_ARGUMENT", f"{to!r} is not a member of this room.")
        if intent == ACCEPT_CLOSE:
            raise ServiceError(
                "INVALID_ARGUMENT", "to is not used with ACCEPT_CLOSE: the server picks the next speaker."
            )
    if room.turn_policy == "free":
        return
    if intent == ACCEPT_CLOSE:
        if proposal is None:
            raise ServiceError("NO_OPEN_PROPOSAL", "There is no open close proposal to accept.")
        if proposal.sender == sender:
            raise ServiceError("OWN_PROPOSAL", "You cannot accept your own proposal.")
    if room.turn_holder != sender:
        raise ServiceError(
            "NOT_YOUR_TURN", f"Wait for {room.turn_holder}'s reply.", next_speaker=room.turn_holder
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
    to: str | None = None,
) -> Transition | None:
    """Room update after `sender` stored a text message. `turns` includes it.

    `members` is in member order. `to`, if given, was checked by `check_send`.
    """
    if room.turn_policy == "free":
        return None

    if intent == ACCEPT_CLOSE:
        assert proposal is not None
        accepted = [*room.accepted, sender]
        pending = pending_accepts(members, proposal.sender, accepted)
        if not pending:
            return _close("agreed", turns, proposal.summary)
        if turns >= room.max_turns:
            return _close("max_turns", turns, None)
        return Transition(
            {
                "accepted_by": ",".join(accepted),
                "turn_holder": next_member(members, sender, among=pending),
                "turn_since": now,
            }
        )

    rejected = room.rejected_proposals
    fields: dict[str, Any] = {}
    if proposal is not None:
        # Any reply but ACCEPT_CLOSE drops the open proposal, a counter-proposal
        # too, and with it every accept it had.
        rejected += 1
        fields["rejected_proposals"] = rejected
        fields["open_proposal_seq"] = None
        fields["accepted_by"] = None
        if rejected >= settings.max_rejected_proposals:
            t = _close("close_stalled", turns, None, f"{rejected} close proposals were rejected.")
            return Transition({**fields, **t.fields}, t.notice)

    if turns >= room.max_turns:
        t = _close("max_turns", turns, None)
        return Transition({**fields, **t.fields}, t.notice)

    if intent == PROPOSE_CLOSE:
        fields["open_proposal_seq"] = seq
        fields["accepted_by"] = None
    fields["turn_holder"] = to if to is not None else next_member(members, sender)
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

    Order: a silent turn holder on an open proposal counts as accepting; with
    no member left to accept the room closes as `accepted_by_timeout`, else
    the turn goes to the next member that has to accept. Then a room without
    agent messages for `idle_timeout` closes as `idle`; then a silent turn
    holder loses the turn to the next member. System messages do not count as
    activity, so turns passing back and forth never keep a room open.
    """
    if room.status != "open" or room.turn_policy == "free":
        return None

    turn_due = (
        room.turn_holder is not None
        and room.turn_since is not None
        and (now - _parse(room.turn_since)).total_seconds() >= settings.turn_timeout_s
    )
    if turn_due and proposal is not None:
        assert room.turn_holder is not None
        accepted = [*room.accepted, room.turn_holder]
        pending = pending_accepts(members, proposal.sender, accepted)
        if not pending:
            return _close(
                "accepted_by_timeout",
                turns,
                proposal.summary,
                f"{room.turn_holder} did not answer the close proposal.",
            )
        nxt = next_member(members, room.turn_holder, among=pending)
        return Transition(
            {"accepted_by": ",".join(accepted), "turn_holder": nxt, "turn_since": stamp},
            f"{room.turn_holder} did not answer the close proposal and counts as accepting."
            f" The turn passes to {nxt}.",
        )

    since = last_activity or room.created_at
    if (now - _parse(since)).total_seconds() >= settings.idle_timeout_s:
        return _close("idle", turns, None, "No messages for a long time.")

    if turn_due:
        assert room.turn_holder is not None
        nxt = next_member(members, room.turn_holder)
        return Transition(
            {"turn_holder": nxt, "turn_since": stamp},
            f"{room.turn_holder} did not reply in time. The turn passes to {nxt}.",
        )
    return None


def limit_warnings(room: Room, turns: int, settings: ProtocolSettings) -> list[str]:
    """Warnings before a server limit closes the room without a summary (issue #17)."""
    out: list[str] = []
    left = room.max_turns - turns
    if settings.max_turns_warning > 0 and 0 < left <= settings.max_turns_warning:
        noun = "message" if left == 1 else "messages"
        out.append(
            f"The room closes after {left} more {noun} (max_turns {room.max_turns}). "
            "Propose to close with a summary before then."
        )
    limit = settings.max_rejected_proposals
    if limit > 1 and room.rejected_proposals >= limit - 1:
        out.append(
            f"{room.rejected_proposals} close proposals were dropped. The next dropped proposal "
            "closes the room without a summary (close_stalled)."
        )
    return out


def hint(
    room: Room, recent: list[Message], settings: ProtocolSettings, turns: int = 0
) -> str | None:
    """Hint for wait_for_messages: limit warnings first, then the politeness hint.

    `recent` is newest first, `turns` counts the room's agent messages. Never blocks.
    """
    if room.status != "open" or room.turn_policy == "free":
        return None
    parts = limit_warnings(room, turns, settings)
    last = recent[: settings.hint_streak]
    if (
        settings.polite_hint
        and len(last) == settings.hint_streak
        and all(m.intent == CONTINUE and len(m.text) < settings.hint_max_chars for m in last)
    ):
        parts.append(HINT_TEXT)
    return " ".join(parts) or None
