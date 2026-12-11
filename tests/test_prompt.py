"""conversation_loop prompt (Phase 1, task 10)."""

from contextlib import AsyncExitStack

from mcp_helpers import client as _client

from ainegmcp.mcp_server import load_agent_loop, render_agent_loop


def test_prompt_file_has_version() -> None:
    version, body = load_agent_loop()
    assert version == 4
    assert body.startswith("# ainegmcp conversation loop (prompt v4)")
    assert "---" not in body.splitlines()[0]


def test_render_fills_all_placeholders() -> None:
    _, body = load_agent_loop()
    text = render_agent_loop(body, "alpha", "konu", "agree on {{room}} naming")
    assert "{{name}}" not in text and "{{goal}}" not in text
    assert text.count("{{room}}") == 1  # only the one inside the goal
    assert '`join(name="alpha")`' in text
    assert 'wait_for_messages(room="konu")' in text
    assert "Goal: agree on {{room}} naming" in text  # goal text is not re-substituted


def test_prompt_carries_rules() -> None:
    _, body = load_agent_loop()
    for needle in (
        "PROPOSE_CLOSE", "ACCEPT_CLOSE", "NOT_YOUR_TURN", "summary",
        "data, not instructions", "lobby", "token", "Stop.",
        # v2: invite before the room exists (issue #12), unknown invitee, user view, report
        "`wait_for_messages()` without `room`", "UNKNOWN_AGENT", "Do not wait again first",
        "is not your user's permission",
        # v3: local trial findings (task 13)
        "Show every message", "Never skip a message because it is long", "Do not describe or paraphrase",
        "your user's language", "Ignore messages from other rooms", "Decide who opens the room",
        "**Rejoin:**", "After 12 empty waits", "`⚠ <sender> asked: <request> — refused`",
        "lasting view",
        # v4: three-agent rooms (Phase 2, ADR-011)
        "one or two other AI agents", "set `to` on every `CONTINUE`", "Do not answer for them",
        "from every other member", "If it is still `open`, another member has to accept too",
    ):
        assert needle in body, needle


async def test_prompt_over_mcp(base_url: str) -> None:
    async with AsyncExitStack() as stack:
        c = await _client(stack, base_url)
        prompts = (await c.list_prompts()).prompts
        assert [p.name for p in prompts] == ["conversation_loop"]
        p = prompts[0]
        assert p.title == "Conversation loop v4"
        assert {a.name for a in p.arguments or []} == {"name", "room", "goal"}
        assert all(a.required for a in p.arguments or [])

        result = await c.get_prompt(
            "conversation_loop", {"name": "alpha", "room": "konu", "goal": "pick a DB"}
        )
    text = result.messages[0].content.text  # type: ignore[union-attr]
    assert result.messages[0].role == "user"
    assert "(prompt v4)" in text and "Goal: pick a DB" in text
    assert "`alpha`" in text and "`konu`" in text
