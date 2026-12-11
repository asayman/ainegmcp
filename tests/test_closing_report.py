"""scripts/closing_report.py (Phase 1, task 12) on a sample transcript."""

import json
from pathlib import Path
from typing import Any

import pytest
from script_helpers import load_script

SAMPLE = Path(__file__).parent / "data" / "closing-sample.json"
cr = load_script("closing_report")


def _sample() -> dict[str, Any]:
    return dict(json.loads(SAMPLE.read_text(encoding="utf-8")))


def test_sample_numbers() -> None:
    """Sample: 4 topic messages, 2 politeness CONTINUEs, a counter-proposal, accept."""
    r = cr.report(_sample())
    assert (r.room, r.status, r.closed_reason) == ("db-choice", "closed", "agreed")
    assert r.turns == 9
    assert r.after_topic == 5  # thanks, welcome, propose, counter-propose, accept
    assert r.politeness == 2
    assert r.rejected_proposals == 1
    assert r.ok is False


def test_clean_close_meets_targets() -> None:
    t = _sample()
    t["messages"] = [m for m in t["messages"] if m["seq"] not in (6, 7, 9)]
    t["rejected_proposals"] = 0
    r = cr.report(t)
    assert (r.turns, r.after_topic, r.politeness, r.ok) == (6, 2, 0, True)


def test_after_topic_target_follows_member_count() -> None:
    """Three agents: propose + two accepts is a clean close; two members: not."""
    t = _sample()
    t["messages"] = [m for m in t["messages"] if m["seq"] not in (6, 7)]  # propose, counter, accept
    t["rejected_proposals"] = 0
    assert cr.report(t).after_topic == 3
    assert cr.report({**t, "members": ["a", "b"]}).ok is False
    assert cr.report({**t, "members": ["a", "b", "c"]}).ok is True


@pytest.mark.parametrize(
    ("text", "intent", "polite"),
    [
        ("Thanks!", "CONTINUE", True),
        ("Teşekkürler, iyi çalışmalar.", "CONTINUE", True),
        ("Rica ederim.", "CONTINUE", True),
        ("Thanks, but what about Y?", "CONTINUE", False),  # a question is substantive
        ("Thanks. " + "x" * 120, "CONTINUE", False),  # long message
        ("Thanks, bye.", "PROPOSE_CLOSE", False),  # greetings belong in close intents
        ("Use the thanksgiving table.", "CONTINUE", False),  # whole words only
        ("Teşekkür ederim.", "CONTINUE", True),  # Turkish stem
        ("SQLite with WAL mode.", "CONTINUE", False),
    ],
)
def test_politeness_heuristic(text: str, intent: str, polite: bool) -> None:
    assert cr.is_politeness({"kind": "text", "intent": intent, "text": text}) is polite


def test_open_room_and_no_topic() -> None:
    t = _sample()
    t.update(status="open", closed_reason=None, rejected_proposals=0)
    t["messages"] = t["messages"][:1]
    r = cr.report(t)
    assert (r.status, r.closed_reason, r.turns, r.after_topic, r.ok) == (
        "open", None, 0, 0, False,
    )


def test_cli_table_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert cr.main([str(SAMPLE)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].split() == [
        "room", "status", "closed_reason", "turns", "after_topic", "politeness", "rejected", "ok",
    ]
    assert out[1].split() == ["db-choice", "closed", "agreed", "9", "5", "2", "1", "no"]

    assert cr.main(["--json", str(SAMPLE), str(SAMPLE)]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(rows) == 2 and rows[0]["after_topic"] == 5


def test_cli_rejects_unknown_version(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({**_sample(), "version": 2}), encoding="utf-8")
    assert cr.main([str(bad)]) == 2
    assert "unsupported transcript version" in capsys.readouterr().err
