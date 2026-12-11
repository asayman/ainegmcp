"""Read-only room transcript for humans (Phase 1, task 9).

`load` reads the room, its members and every message. `to_json` and
`to_markdown` render it. Both put the closing state and summary first
(docs/architecture/conversation-protocol.md). The JSON form is the input of
`scripts/closing_report.py` (docs/plan/closing-experiments.md).

File messages and attachments are shown with name, version and size
(Phase 3). After the retention job purges a closed room, the transcript
keeps the closing state, summary and turn count; `purged_at` says when
the messages and files went (Phase 4). The JSON keeps `file_id` and the `attachments` id list as they
were and adds `file` and `attachment_files`, so `version` stays 1.

Access control lives in `app.BearerAuth`: only the admin token reaches here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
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
    files: dict[str, db.FileRecord] = field(default_factory=dict)


async def load(database: Database, room: str) -> Transcript | None:
    async with database.read() as c:
        found = await db.get_room(c, room)
        if found is None:
            return None
        members = [m.agent for m in await db.list_members(c, room)]
        turns = await db.count_turns(c, room)
        if found.turns_at_purge is not None:  # messages are gone (retention)
            turns = found.turns_at_purge
        messages = await db.all_messages(c, room)
        ids = [m.file_id for m in messages if m.file_id is not None]
        ids += [i for m in messages for i in m.attachments or ()]
        files = await db.files_by_ids(c, ids)
    return Transcript(found, members, turns, messages, files)


def _file(file_id: str, files: dict[str, db.FileRecord]) -> dict[str, Any]:
    f = files.get(file_id)
    if f is None:
        return {"id": file_id}
    out: dict[str, Any] = {
        "id": f.id, "name": f.name, "version": f.version, "size": f.size, "mime": f.mime,
    }
    if f.status == "deleted":
        out["deleted"] = True
    return out


def _message(m: db.Message, files: dict[str, db.FileRecord]) -> dict[str, Any]:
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
        out["file"] = _file(m.file_id, files)
    if m.attachments:
        out["attachments"] = m.attachments
        out["attachment_files"] = [_file(i, files) for i in m.attachments]
    return out


def to_json(t: Transcript) -> dict[str, Any]:
    r = t.room
    return {
        "version": TRANSCRIPT_VERSION,
        "room": r.name,
        "status": r.status,
        "closed_reason": r.closed_reason,
        "closed_at": r.closed_at,
        "purged_at": r.purged_at,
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
        "messages": [_message(m, t.files) for m in t.messages],
    }


def _quote(text: str) -> str:
    """Quote every line, so message text cannot forge transcript headings."""
    return "\n".join(f"> {line}".rstrip() for line in (text or "").splitlines() or [""])


def _inline(text: str) -> str:
    return " ".join(text.split())


def _size(n: int | None) -> str:
    if n is None:
        return "? B"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _file_line(file_id: str, files: dict[str, db.FileRecord]) -> str:
    """`name` vN (size, mime[, deleted]). File names cannot hold a backtick."""
    f = files.get(file_id)
    if f is None:
        return f"`{file_id}` (unknown)"
    extra = [_size(f.size)]
    if f.mime:
        extra.append(f.mime)
    if f.status == "deleted":
        extra.append("deleted")
    return f"`{f.name}` v{f.version} ({', '.join(extra)})"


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
    if r.purged_at:
        lines.append(f"- Messages and files deleted (retention): {r.purged_at}")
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
            lines += ["", f"File: {_file_line(m.file_id, t.files)}"]
        if m.attachments:
            names = ", ".join(_file_line(i, t.files) for i in m.attachments)
            lines += ["", f"Attachments: {names}"]
    return "\n".join(lines) + "\n"
