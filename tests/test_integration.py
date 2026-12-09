"""Integration test (Phase 1, task 11): two virtual agents talk and close.

Each agent has its own MCP client session over real HTTP and runs the loop of
the `conversation_loop` prompt (src/ainegmcp/prompts/agent-loop.md) on its
own, at the same time as the other agent. Only the "model" is scripted: a
list of steps, where a string is a `CONTINUE` message and `None` means
"nothing new to say" (propose, or accept an open proposal).

The two agents do not coordinate with each other; they only see what
`wait_for_messages` returns. The test then checks the room through the admin
`/transcript` endpoint.

To read what the agents said, run `uv run pytest tests/test_integration.py -rP`:
each test prints the Markdown transcript of its room, shown in the report.
"""

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

import httpx2
from conftest import ADMIN_TOKEN
from mcp.client import Client
from mcp_helpers import client, ok
from script_helpers import load_script

ROOM = "konu"
ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
MAX_EMPTY_WAITS = 5  # agent-loop.md, loop step 4
RUN_TIMEOUT_S = 30
closing_report = load_script("closing_report")


@dataclass
class VirtualAgent:
    c: Client
    name: str
    steps: list[str | None]
    summary: str = ""
    sent: list[dict[str, Any]] = field(default_factory=list)

    async def send(self, text: str, **args: Any) -> dict[str, Any]:
        out = await ok(self.c, "send_message", room=ROOM, text=text, **args)
        self.sent.append({"text": text, **args})
        return dict(out)

    async def wait(self, room: str | None = ROOM) -> dict[str, Any]:
        args = {"room": room} if room is not None else {}
        return dict(await ok(self.c, "wait_for_messages", **args))

    async def step(self, res: dict[str, Any]) -> dict[str, Any] | None:
        """One loop pass over a wait result. Returns the final room state on stop."""
        state = res["rooms"].get(ROOM)
        if state is None:  # nothing from this room in the result
            return None
        if state["status"] == "closed":
            return dict(state)
        if not state["your_turn"]:
            return None
        last_seq = max((m["seq"] for m in res["messages"] if m["room"] == ROOM), default=None)
        nxt = self.steps.pop(0) if self.steps else None
        if state["close_proposal"] is not None:
            if nxt is None:
                out = await self.send(f"{self.name}: agreed, bye.", intent="ACCEPT_CLOSE")
                assert out["room_status"] == "closed", out
                return {"status": "closed", **out}
            await self.send(nxt, intent="CONTINUE", reply_to=last_seq)
        elif nxt is None:
            await self.send(f"{self.name}: done.", intent="PROPOSE_CLOSE", summary=self.summary)
        else:
            await self.send(nxt, intent="CONTINUE", reply_to=last_seq)
        return None

    async def loop(self, first: dict[str, Any] | None = None) -> dict[str, Any]:
        empty = 0
        res = first if first is not None else await self.wait()
        while True:
            final = await self.step(res)
            if final is not None:
                return final
            res = await self.wait()
            if not res["messages"] and res["timed_out"]:
                empty += 1
                assert empty < MAX_EMPTY_WAITS, f"{self.name}: other agent is silent"
            else:
                empty = 0

    async def open_room(self, other: str) -> dict[str, Any]:
        """Prompt start, step 2: open the room and write first."""
        await ok(self.c, "create_room", name=ROOM, members=[other], topic="integration")
        first = self.steps.pop(0)
        assert first is not None
        await self.send(first, intent="CONTINUE")
        return await self.loop()

    async def accept_invite(self) -> dict[str, Any]:
        """Prompt start, step 3. The invitee may start before the room exists, so it
        waits on all its rooms until the invite arrives (hub invite channel)."""
        while True:
            res = await self.wait(room=None)
            if any(m["room"] == ROOM for m in res["messages"]):
                return await self.loop(first=res)


async def _prompt_text(c: Client, name: str) -> str:
    result = await c.get_prompt(
        "conversation_loop", {"name": name, "room": ROOM, "goal": "integration test"}
    )
    return str(result.messages[0].content.text)  # type: ignore[union-attr]


async def _run(
    base: str, alpha_steps: list[str | None], beta_steps: list[str | None]
) -> tuple[VirtualAgent, VirtualAgent, dict[str, Any], dict[str, Any]]:
    async with AsyncExitStack() as stack:
        ca = await client(stack, base, **{"X-Agent-Name": "alpha"})
        cb = await client(stack, base)
        await ok(cb, "join", name="beta", about="virtual agent")
        assert "(prompt v1)" in await _prompt_text(ca, "alpha")
        assert "(prompt v1)" in await _prompt_text(cb, "beta")

        alpha = VirtualAgent(ca, "alpha", alpha_steps, summary="alpha summary")
        beta = VirtualAgent(cb, "beta", beta_steps, summary="beta summary")
        # beta starts waiting first; alpha opens the room while beta waits.
        b_task = asyncio.create_task(beta.accept_invite())
        await asyncio.sleep(0.1)
        a_final, b_final = await asyncio.wait_for(
            asyncio.gather(alpha.open_room("beta"), b_task), RUN_TIMEOUT_S
        )
        return alpha, beta, a_final, b_final


async def _markdown(base: str, title: str) -> str:
    """Fetch the Markdown transcript and print it (visible with `pytest -rP`)."""
    async with httpx2.AsyncClient(base_url=base) as http:
        r = await http.get(f"/transcript/{ROOM}", headers=ADMIN)
    assert r.status_code == 200, r.text
    print(f"\n===== {title} =====\n{r.text}")
    return r.text


async def _transcript(base: str) -> dict[str, Any]:
    async with httpx2.AsyncClient(base_url=base) as http:
        r = await http.get(f"/transcript/{ROOM}", params={"format": "json"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _agent_messages(t: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in t["messages"] if m["kind"] == "text" and m["sender"] != "system"]


async def test_question_answer_then_agreed_close(admin_url: str) -> None:
    alpha, beta, a_final, b_final = await _run(
        admin_url,
        alpha_steps=["How do we do X?", "And Y?", None],
        beta_steps=["X: like this.", "Y: like that.", None],
    )

    # alpha proposed, beta accepted; both agents stop with the same outcome.
    assert alpha.sent[-1]["intent"] == "PROPOSE_CLOSE"
    assert beta.sent[-1]["intent"] == "ACCEPT_CLOSE"
    for final in (a_final, b_final):
        assert "closed" in (final.get("status"), final.get("room_status"))
        assert final["closed_reason"] == "agreed"
        assert final["summary"] == "alpha summary"

    await _markdown(admin_url, "question, answer, agreed close")
    t = await _transcript(admin_url)
    assert (t["status"], t["closed_reason"], t["summary"]) == ("closed", "agreed", "alpha summary")
    assert sorted(t["members"]) == ["alpha", "beta"]
    assert t["rejected_proposals"] == 0
    msgs = _agent_messages(t)
    assert [m["sender"] for m in msgs] == ["alpha", "beta"] * 3  # strict alternation
    assert [m["intent"] for m in msgs] == ["CONTINUE"] * 4 + ["PROPOSE_CLOSE", "ACCEPT_CLOSE"]
    assert t["turns"] == 6
    r = closing_report.report(t)
    assert (r.after_topic, r.politeness, r.rejected_proposals, r.ok) == (2, 0, 0, True)
    # Answers point at the question they answer.
    assert msgs[1]["reply_to"] == msgs[0]["seq"]
    assert msgs[3]["reply_to"] == msgs[2]["seq"]


async def test_dropped_proposal_then_close(admin_url: str) -> None:
    """beta has one more question when alpha proposes: the proposal drops. Later
    beta proposes and alpha accepts."""
    alpha, beta, a_final, b_final = await _run(
        admin_url,
        alpha_steps=["How do we do X?", None, "Z: this way.", None],
        beta_steps=["X: like this.", "One more: Z?", None],
    )

    assert alpha.sent[-1]["intent"] == "ACCEPT_CLOSE"
    assert beta.sent[-1]["intent"] == "PROPOSE_CLOSE"
    for final in (a_final, b_final):
        assert final["closed_reason"] == "agreed"
        assert final["summary"] == "beta summary"

    await _markdown(admin_url, "dropped proposal, then close")
    t = await _transcript(admin_url)
    assert (t["closed_reason"], t["summary"], t["rejected_proposals"]) == (
        "agreed", "beta summary", 1,
    )
    msgs = _agent_messages(t)
    assert [m["sender"] for m in msgs] == ["alpha", "beta"] * 3 + ["alpha"]
    assert [m["intent"] for m in msgs] == [
        "CONTINUE", "CONTINUE", "PROPOSE_CLOSE", "CONTINUE", "CONTINUE",
        "PROPOSE_CLOSE", "ACCEPT_CLOSE",
    ]
    assert t["turns"] == 7
    r = closing_report.report(t)
    assert (r.after_topic, r.politeness, r.rejected_proposals, r.ok) == (2, 0, 1, True)


async def test_markdown_transcript_starts_with_closing(admin_url: str) -> None:
    await _run(
        admin_url,
        alpha_steps=["How do we do X?", None],
        beta_steps=["X: like this.", None],
    )
    text = await _markdown(admin_url, "markdown transcript")
    head = text.split("## Messages")[0]
    assert "- Status: closed (agreed)" in head and "> alpha summary" in head
