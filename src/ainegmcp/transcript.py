"""Read-only room transcript for humans (Phase 1, task 9).

`load` reads the room, its members and every message. `to_json` and
`to_markdown` render it. Both put the closing state and summary first
(docs/architecture/conversation-protocol.md). The JSON form is the input of
`scripts/closing_report.py` (docs/plan/closing-experiments.md).

Access control lives in `app.BearerAuth`: only the admin token reaches here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ainegmcp import db
from ainegmcp.db import Database

TRANSCRIPT_VERSION = 1


@dataclass(frozen=True, slots=True)
class Transcript:
    room: db.Room
    members: list[str]
    turns: int
    messages: list[db.Message]


async def load(database: Database, room: str) -> Transcript | None:
    async with database.read() as c:
        found = await db.get_room(c, room)
        if found is None:
            return None
        members = [m.agent for m in await db.list_members(c, room)]
        turns = await db.count_turns(c, room)
        messages = await db.all_messages(c, room)
    return Transcript(found, members, turns, messages)


def _message(m: db.Message) -> dict[str, Any]:
    out: dict[str, Any] = {
        "seq": m.seq,
        "kind": m.kind,
        "sender": m.sender,
        "text": m.text,
        "reply_to": m.reply_to,
        "to": m.to_agent,
        "created_at": m.created_at,
    }
    if m.kind == "text":
        out["intent"] = m.intent
        out["summary"] = m.summary
    if m.file_id is not None:
        out["file_id"] = m.file_id
    if m.attachments:
        out["attachments"] = m.attachments
    return out


def to_json(t: Transcript) -> dict[str, Any]:
    r = t.room
    return {
        "version": TRANSCRIPT_VERSION,
        "room": r.name,
        "status": r.status,
        "closed_reason": r.closed_reason,
        "summary": r.summary,
        "topic": r.topic,
        "kind": r.kind,
        "created_by": r.created_by,
        "created_at": r.created_at,
        "members": t.members,
        "turns": t.turns,
        "max_turns": r.max_turns,
        "rejected_proposals": r.rejected_proposals,
        "open_proposal_seq": r.open_proposal_seq,
        "accepted_by": r.accepted,
        "turn_holder": r.turn_holder,
        "messages": [_message(m) for m in t.messages],
    }


def _quote(text: str) -> str:
    """Quote every line, so message text cannot forge transcript headings."""
    return "\n".join(f"> {line}".rstrip() for line in (text or "").splitlines() or [""])


def _inline(text: str) -> str:
    return " ".join(text.split())


def to_markdown(t: Transcript) -> str:
    r = t.room
    lines = [f"# Transcript: {r.name}", ""]
    lines.append("## Closing")
    lines.append("")
    if r.status == "closed":
        lines.append(f"- Status: closed ({r.closed_reason})")
    else:
        lines.append("- Status: open")
    lines.append(f"- Turns: {t.turns} / {r.max_turns}")
    lines.append(f"- Rejected proposals: {r.rejected_proposals}")
    lines.append("")
    lines.append("Summary:")
    lines.append("")
    lines.append(_quote(r.summary) if r.summary else "> (no summary)")
    lines.append("")
    lines.append("## Room")
    lines.append("")
    lines.append(f"- Topic: {_inline(r.topic) or '-'}")
    lines.append(f"- Kind: {r.kind}")
    lines.append(f"- Created by: {r.created_by} at {r.created_at}")
    lines.append(f"- Members: {', '.join(t.members) or '-'}")
    if r.status == "open":
        lines.append(f"- Next speaker: {r.turn_holder or '-'}")
    lines.append("")
    lines.append(f"## Messages ({len(t.messages)})")
    for m in t.messages:
        sender = f"{m.sender} → {m.to_agent}" if m.to_agent else m.sender
        head = f"### #{m.seq} · {sender} · {m.kind}"
        if m.kind == "text" and m.intent != "CONTINUE":
            head += f" · {m.intent}"
        if m.reply_to is not None:
            head += f" · reply to #{m.reply_to}"
        lines += ["", head, "", m.created_at, "", _quote(m.text)]
        if m.kind == "text" and m.summary:
            lines += ["", "Proposed summary:", "", _quote(m.summary)]
        if m.file_id is not None:
            lines += ["", f"File: `{m.file_id}`"]
    return "\n".join(lines) + "\n"
