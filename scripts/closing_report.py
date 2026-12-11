"""Closing metrics from `/transcript/{room}?format=json` files (Phase 1, task 12).

Computes the automatic metrics of docs/plan/closing-experiments.md:

* `closed_reason`
* `turns`: agent text messages (`kind=text`)
* `after_topic`: agent text messages after the topic ended. The topic ends at
  the last substantive `CONTINUE` message (not politeness). Target: <= the
  number of members, that is `PROPOSE_CLOSE` + one `ACCEPT_CLOSE` from every
  other member (2 in a two-agent room, 3 with three agents).
* `politeness`: pure politeness `CONTINUE` messages. Target: 0.
* `rejected_proposals`: recorded as is.

A politeness message is a `CONTINUE` text message that is short
(< 120 characters, the polite-hint threshold), has no question mark, and
contains a thanks or goodbye phrase (English or Turkish). This is a heuristic;
the human check in the experiment plan still reads the transcript.

Usage:
    uv run python scripts/closing_report.py room1.json [room2.json ...]
    uv run python scripts/closing_report.py --json room1.json
    curl ... '/transcript/konu?format=json' | uv run python scripts/closing_report.py -

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any

SUPPORTED_VERSION = 1
POLITE_MAX_CHARS = 120
AFTER_TOPIC_TARGET = 2  # two-agent room; the target is the member count

# Whole phrases: matched on word boundaries, case ignored.
POLITE_PHRASES = (
    # English
    "thanks", "thank you", "thx", "you're welcome", "you are welcome", "no problem",
    "my pleasure", "glad to help", "happy to help", "bye", "goodbye", "see you",
    "cheers", "have a good", "have a nice", "take care",
    # Turkish
    "sağ ol", "sağol", "sağolun", "rica ederim", "ne demek", "görüşürüz", "hoşça kal",
    "iyi çalışmalar", "kolay gelsin",
)
# Stems: any word that starts with one (teşekkürler, teşekkür ederim).
POLITE_STEMS = ("teşekkür",)
_POLITE_RE = re.compile(
    r"(?<!\w)(?:"
    + "|".join(re.escape(p) + r"(?!\w)" for p in POLITE_PHRASES)
    + "|"
    + "|".join(re.escape(p) for p in POLITE_STEMS)
    + ")",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Report:
    room: str
    status: str
    closed_reason: str | None
    turns: int
    after_topic: int
    politeness: int
    rejected_proposals: int
    ok: bool  # all automatic targets met


def is_politeness(msg: dict[str, Any]) -> bool:
    if msg.get("kind") != "text" or msg.get("intent", "CONTINUE") != "CONTINUE":
        return False
    text = (msg.get("text") or "").strip()
    if not text or len(text) >= POLITE_MAX_CHARS or "?" in text:
        return False
    return _POLITE_RE.search(text.lower()) is not None


def _agent_text(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in messages if m.get("kind") == "text"]


def report(transcript: dict[str, Any]) -> Report:
    version = transcript.get("version")
    if version != SUPPORTED_VERSION:
        raise ValueError(f"unsupported transcript version: {version!r}")
    msgs = _agent_text(transcript["messages"])
    last_topic = -1
    for i, m in enumerate(msgs):
        if m.get("intent", "CONTINUE") == "CONTINUE" and not is_politeness(m):
            last_topic = i
    after = len(msgs) - (last_topic + 1)
    polite = sum(1 for m in msgs if is_politeness(m))
    reason = transcript.get("closed_reason")
    target = max(AFTER_TOPIC_TARGET, len(transcript.get("members") or []))
    return Report(
        room=transcript["room"],
        status=transcript["status"],
        closed_reason=reason,
        turns=len(msgs),
        after_topic=after,
        politeness=polite,
        rejected_proposals=int(transcript.get("rejected_proposals") or 0),
        ok=reason == "agreed" and after <= target and polite == 0,
    )


def _load(path: str) -> dict[str, Any]:
    if path == "-":
        return dict(json.load(sys.stdin))
    with open(path, encoding="utf-8") as f:
        return dict(json.load(f))


def _table(rows: list[Report]) -> str:
    head = ("room", "status", "closed_reason", "turns", "after_topic", "politeness",
            "rejected", "ok")
    body = [
        (r.room, r.status, r.closed_reason or "-", str(r.turns), str(r.after_topic),
         str(r.politeness), str(r.rejected_proposals), "yes" if r.ok else "no")
        for r in rows
    ]
    widths = [max(len(x) for x in col) for col in zip(head, *body, strict=True)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip()
             for row in (head, *body)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Closing metrics from transcript JSON.")
    parser.add_argument("files", nargs="+", help="transcript JSON files, or - for stdin")
    parser.add_argument("--json", action="store_true", help="print JSON lines")
    args = parser.parse_args(argv)
    try:
        rows = [report(_load(p)) for p in args.files]
    except (OSError, ValueError, KeyError) as exc:
        print(f"closing_report: {exc}", file=sys.stderr)
        return 2
    if args.json:
        for r in rows:
            print(json.dumps(asdict(r), ensure_ascii=False))
    else:
        print(_table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
