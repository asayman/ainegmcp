"""Integration test (Phase 2, task 7): three virtual agents talk and close.

Like tests/test_integration.py, but with three MCP client sessions and the
v4 rules of `conversation_loop` (ADR-011): every CONTINUE and PROPOSE_CLOSE
names the next speaker with `to`, and the room closes only when every member
but the proposer accepted. Each agent runs on its own and only sees what
`wait_for_messages` returns.

A step is `(text, to)` for a CONTINUE message, or None for "nothing new to
say" (propose, or accept the open proposal). Run with `-rP` to see the
Markdown transcript.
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

ROOM = "design"
ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
MAX_EMPTY_WAITS = 5
RUN_TIMEOUT_S = 30
closing_report = load_script("closing_report")

Step = tuple[str, str] | None


@dataclass
class VirtualAgent:
    c: Client
    name: str
    steps: list[Step]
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
        state = res["rooms"].get(ROOM)
        if state is None:
            return None
        if state["status"] == "closed":
            return dict(state)
        if not state["your_turn"]:
            return None
        last_seq = max((m["seq"] for m in res["messages"] if m["room"] == ROOM), default=None)
        nxt = self.steps.pop(0) if self.steps else None
        if state["close_proposal"] is not None and nxt is None:
            out = await self.send(f"{self.name}: agreed.", intent="ACCEPT_CLOSE")
            # With three members one accept may leave the room open: keep looping.
            return {"status": "closed", **out} if out["room_status"] == "closed" else None
        if nxt is None:
            await self.send(f"{self.name}: done.", intent="PROPOSE_CLOSE", summary=self.summary)
        else:
            text, to = nxt
            await self.send(text, intent="CONTINUE", reply_to=last_seq, to=to)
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
                assert empty < MAX_EMPTY_WAITS, f"{self.name}: other agents are silent"
            else:
                empty = 0

    async def open_room(self, others: list[str]) -> dict[str, Any]:
        await ok(self.c, "create_room", name=ROOM, members=others, topic="three agents")
        first = self.steps.pop(0)
        assert first is not None
        text, to = first
        await self.send(text, intent="CONTINUE", to=to)
        return await self.loop()

    async def accept_invite(self) -> dict[str, Any]:
        while True:
            res = await self.wait(room=None)
            if any(m["room"] == ROOM for m in res["messages"]):
                return await self.loop(first=res)


async def _run(base: str, steps: dict[str, list[Step]]) -> dict[str, VirtualAgent]:
    async with AsyncExitStack() as stack:
        agents = {}
        for name in ("alpha", "beta", "gamma"):
            c = await client(stack, base, name)
            await ok(c, "join", name=name, about="virtual agent")
            agents[name] = VirtualAgent(c, name, steps[name], summary=f"{name} summary")
        waiting = [asyncio.create_task(agents[n].accept_invite()) for n in ("beta", "gamma")]
        await asyncio.sleep(0.1)
        finals = await asyncio.wait_for(
            asyncio.gather(agents["alpha"].open_room(["beta", "gamma"]), *waiting), RUN_TIMEOUT_S
        )
        for final in finals:
            assert final["closed_reason"] == "agreed", final
        return agents


async def _transcript(base: str) -> dict[str, Any]:
    async with httpx2.AsyncClient(base_url=base) as http:
        md = await http.get(f"/transcript/{ROOM}", headers=ADMIN)
        print(f"\n===== three agents =====\n{md.text}")
        r = await http.get(f"/transcript/{ROOM}", params={"format": "json"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _agent_messages(t: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in t["messages"] if m["kind"] == "text"]


async def test_three_agents_address_and_close(admin_url: str) -> None:
    """T-09 and T-10 in CI: the addressee answers next; all others accept."""
    await _run(
        admin_url,
        {
            "alpha": [("gamma, can you do X?", "gamma"), ("beta, is Y fine?", "beta"), None],
            "beta": [("Y is fine.", "alpha")],
            "gamma": [("X: yes, like this.", "alpha")],
        },
    )
    t = await _transcript(admin_url)
    assert (t["status"], t["closed_reason"], t["summary"]) == ("closed", "agreed", "alpha summary")
    assert t["members"] == ["alpha", "beta", "gamma"]
    msgs = _agent_messages(t)
    assert [(m["sender"], m["to"]) for m in msgs] == [
        ("alpha", "gamma"),
        ("gamma", "alpha"),
        ("alpha", "beta"),
        ("beta", "alpha"),
        ("alpha", None),  # PROPOSE_CLOSE without to: round-robin gives beta the turn
        ("beta", None),  # ACCEPT_CLOSE, room stays open for gamma
        ("gamma", None),  # ACCEPT_CLOSE closes it
    ]
    assert [m["intent"] for m in msgs][-3:] == ["PROPOSE_CLOSE", "ACCEPT_CLOSE", "ACCEPT_CLOSE"]
    r = closing_report.report(t)
    assert (r.politeness, r.rejected_proposals, r.ok) == (0, 0, True)


async def test_three_agents_question_drops_proposal(admin_url: str) -> None:
    """gamma still has a question after beta accepted: the proposal drops."""
    await _run(
        admin_url,
        {
            "alpha": [("Plan: A then B. Thoughts?", "beta"), None, ("Then B first.", "gamma"), None],
            "beta": [("Fine with me.", "alpha")],
            "gamma": [("Wait: should B come first?", "alpha")],
        },
    )
    t = await _transcript(admin_url)
    assert (t["closed_reason"], t["rejected_proposals"]) == ("agreed", 1)
    msgs = _agent_messages(t)
    assert [(m["sender"], m["intent"]) for m in msgs] == [
        ("alpha", "CONTINUE"),
        ("beta", "CONTINUE"),
        ("alpha", "PROPOSE_CLOSE"),
        ("beta", "ACCEPT_CLOSE"),
        ("gamma", "CONTINUE"),  # drops the proposal and beta's accept
        ("alpha", "CONTINUE"),
        ("gamma", "PROPOSE_CLOSE"),
        ("alpha", "ACCEPT_CLOSE"),  # round-robin after gamma: alpha, then beta
        ("beta", "ACCEPT_CLOSE"),
    ]
