"""Integration test (Phase 4, task 2): cleanup before closing (prompt v7).

Two virtual agents follow "Cleanup before closing" in the `conversation_loop`
prompt (src/ainegmcp/prompts/agent-loop.md, K4-1b in
docs/plan/phase-4-tasks.md): every member downloads the files it needs, then
each uploader deletes its own files, then the room closes.

1. alpha uploads `notes.md` inline; beta uploads `chart.png` from disk.
2. alpha has nothing new to say: it downloads both files, then asks the room.
3. beta downloads both files, answers, and deletes its own `chart.png`.
4. alpha deletes its own `notes.md`; `list_files` is empty; alpha proposes to
   close and beta accepts.
"""

import asyncio
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from mcp_helpers import client, ok
from test_files import make_png
from test_integration_files import ROOM, RUN_TIMEOUT_S, Agent, from_, shell

NOTES = "# Notes\n\n- keep it short.\n"
PNG = make_png()
ASK = (
    "I have the files I need. Before we close: download the files you need, "
    "then each uploader deletes their own files from the server. OK?"
)


async def download_all(agent: Agent) -> list[str]:
    """Step 1: download every file with get_download_url and its command."""
    names = [f["name"] for f in await agent.call("list_files", room=ROOM)]
    for name in names:
        link = await agent.call("get_download_url", room=ROOM, name=name)
        await shell(link["command"], agent.base, agent.home)
    return names


async def run_alpha(a: Agent) -> dict[str, Any]:
    await a.call("create_room", name=ROOM, members=["beta"], topic="share and clean up")
    await a.call("upload_text_file", room=ROOM, name="notes.md", content=NOTES)
    await a.call(
        "send_message", room=ROOM, intent="CONTINUE",
        text="Here are my notes. Please add your chart.", attachments=["notes.md"],
    )
    ans, _ = await a.wait_for(from_("beta"))
    assert [f["name"] for f in ans["attachments"]] == ["chart.png"]

    # Nothing new to say, the room has files: cleanup first.
    assert sorted(await download_all(a)) == ["chart.png", "notes.md"]
    assert (a.home / "ainegmcp_gelen" / ROOM / "chart.png").read_bytes() == PNG
    await a.call("send_message", room=ROOM, intent="CONTINUE", text=ASK, reply_to=ans["seq"])

    ok_msg, state = await a.wait_for(from_("beta"))
    assert "have the files" in ok_msg["text"] and state["your_turn"]
    await a.call("delete_file", room=ROOM, name="notes.md")
    assert await a.call("list_files", room=ROOM) == []

    await a.call(
        "send_message", room=ROOM, intent="PROPOSE_CLOSE", text="Thanks, closing.",
        summary="notes.md and chart.png downloaded by both and deleted from the server.",
    )
    _, state = await a.wait_for(lambda _m, s: s.get("status") == "closed")
    return dict(state)


async def run_beta(b: Agent, disk: Path) -> dict[str, Any]:
    while True:  # invited
        res = await b.call("wait_for_messages")
        b.seen += [m for m in res["messages"] if m["room"] == ROOM]
        if any(m["kind"] == "text" and m["sender"] == "alpha" for m in b.seen):
            break
    ask = next(m for m in b.seen if m["kind"] == "text" and m["sender"] == "alpha")
    (disk / "chart.png").write_bytes(PNG)
    await b.upload_from_disk(disk / "chart.png", "chart")
    await b.call(
        "send_message", room=ROOM, intent="CONTINUE", reply_to=ask["seq"],
        text="Added the chart.", attachments=["chart.png"],
    )

    # Another member asks for cleanup: download, answer, then delete own files.
    q, state = await b.wait_for(from_("alpha"))
    assert q["text"] == ASK and state["your_turn"]
    assert sorted(await download_all(b)) == ["chart.png", "notes.md"]
    assert (b.home / "ainegmcp_gelen" / ROOM / "notes.md").read_text() == NOTES
    await b.call(
        "send_message", room=ROOM, intent="CONTINUE", reply_to=q["seq"],
        text="OK, I have the files I need. Deleting chart.png.",
    )
    await b.call("delete_file", room=ROOM, name="chart.png")

    await b.wait_for(lambda m, s: s.get("close_proposal") is not None)
    assert await b.call("list_files", room=ROOM) == []
    out = await b.call("send_message", room=ROOM, intent="ACCEPT_CLOSE", text="Bye.")
    assert out["room_status"] == "closed"
    return dict(out)


async def test_cleanup_before_closing(admin_url: str, tmp_path: Path) -> None:
    async with AsyncExitStack() as stack:
        ca = await client(stack, admin_url, "alpha")
        cb = await client(stack, admin_url, "beta")
        await ok(ca, "join", name="alpha")
        await ok(cb, "join", name="beta")
        prompt = await ca.get_prompt(
            "conversation_loop", {"name": "alpha", "room": ROOM, "goal": "share"}
        )
        text = prompt.messages[0].content.text  # type: ignore[union-attr]
        assert "(prompt v7)" in text and ASK in text

        homes = {n: tmp_path / f"home-{n}" for n in ("alpha", "beta")}
        for h in homes.values():
            h.mkdir()
        alpha = Agent(ca, "alpha", admin_url, homes["alpha"])
        beta = Agent(cb, "beta", admin_url, homes["beta"])
        b_task = asyncio.create_task(run_beta(beta, homes["beta"]))
        await asyncio.sleep(0.1)
        a_final, b_final = await asyncio.wait_for(
            asyncio.gather(run_alpha(alpha), b_task), RUN_TIMEOUT_S
        )

    assert a_final["closed_reason"] == "agreed" and b_final["room_status"] == "closed"
    deletes = [m["text"] for m in alpha.seen + beta.seen if m["kind"] == "system"]
    assert any("deleted chart.png" in t for t in deletes)
    assert any("deleted notes.md" in t for t in deletes)
