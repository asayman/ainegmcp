"""Integration test (Phase 3, task 10): two virtual agents share files.

Each agent has its own MCP client session over real HTTP and follows the
"Files" section of the `conversation_loop` prompt v6
(src/ainegmcp/prompts/agent-loop.md). The shell side of the prompt is real
too: the `command` lines from `request_upload` and `read_file` run with the
system `curl`, with HOME pointed at a temporary folder so the download lands
in `~/ainegmcp_gelen/<room>/<name>`.

The talk (T-11 – T-13 paths, plus versions and delete):

1. alpha opens the room, uploads `notes.md` inline and asks beta to read it
   and `plan.pdf`, with `notes.md` as an attachment.
2. beta reads `notes.md` in pages, sees that `plan.pdf` is missing and asks
   alpha: "can you upload it?"
3. alpha uploads `plan.pdf` and `chart.png` from disk with a ticket and
   `curl`, then answers.
4. beta reads the PDF text, downloads the PNG with the `command`, uploads its
   own edit of `notes.md` (version 2) and answers.
5. alpha reads version 2, deletes its own version 1 (deleting all versions is
   refused: version 2 is beta's) and proposes to close; beta accepts.

Run with `-rP` to see the Markdown transcript.
"""

import asyncio
import os
from collections.abc import Callable
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import httpx2
from conftest import ADMIN_TOKEN
from mcp.client import Client
from mcp_helpers import client, err, ok
from test_files import make_pdf, make_png

ROOM = "docs"
ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
PUBLIC = "http://localhost:8000"  # public_url in conftest.py
RUN_TIMEOUT_S = 30
MAX_EMPTY_WAITS = 5

NOTES_V1 = "# Notes\n\n" + "".join(f"- point {i}: keep it short.\n" for i in range(400))
NOTES_V2 = NOTES_V1 + "- beta: point 400 added after review.\n"
PDF = make_pdf("Plan page one: scope", "Plan page two: dates")
PNG = make_png()

Msg = dict[str, Any]


async def shell(command: str, base: str, home: Path) -> None:
    """Run a `command` from a tool result, as an agent would in its shell."""
    proc = await asyncio.create_subprocess_shell(
        command.replace(PUBLIC, base),
        env={**os.environ, "HOME": str(home)},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, error = await proc.communicate()
    assert proc.returncode == 0, (command, out, error)


class Agent:
    def __init__(self, c: Client, name: str, base: str, home: Path) -> None:
        self.c, self.name, self.base, self.home = c, name, base, home
        self.seen: list[Msg] = []  # every message of ROOM this agent got
        self.shown: list[str] = []  # lines for its user ("Your user" section)

    async def call(self, tool: str, **args: Any) -> Any:
        return await ok(self.c, tool, **args)

    async def wait_for(self, pred: Callable[[Msg, dict[str, Any]], bool]) -> tuple[Msg, Any]:
        """Wait (loop step 1) until a message of ROOM matches `pred`."""
        empty = 0
        while True:
            res = await self.call("wait_for_messages", room=ROOM)
            state = res["rooms"].get(ROOM, {})
            hit = None
            for m in res["messages"]:
                if m["room"] != ROOM:
                    continue
                self.seen.append(m)
                if m["kind"] == "file":
                    f = m["file"]
                    self.shown.append(f"{m['sender']} uploaded {f['name']} (v{f['version']})")
                if hit is None and pred(m, state):
                    hit = m
            if hit is not None:
                return hit, state
            empty = empty + 1 if res["timed_out"] else 0
            assert empty < MAX_EMPTY_WAITS, f"{self.name}: nothing arrived"

    async def read_all(self, name: str, version: int | None = None) -> str:
        """Read a text file page by page until next_offset is null."""
        args: dict[str, Any] = {"room": ROOM, "name": name, "length": 4096}
        if version is not None:
            args["version"] = version
        parts, offset, pages = [], 0, 0
        while offset is not None:
            out = await self.call("read_file", offset=offset, **args)
            parts.append(out["content"])
            offset, pages = out["next_offset"], pages + 1
        if len(parts[0]) == 4096:
            assert pages > 1
        return "".join(parts)

    async def upload_from_disk(self, path: Path, note: str) -> dict[str, Any]:
        req = await self.call(
            "request_upload", room=ROOM, name=path.name, size=path.stat().st_size, note=note
        )
        assert "<local_path>" in req["command"]
        await shell(req["command"].replace("<local_path>", str(path)), self.base, self.home)
        return dict(req)


def from_(sender: str, kind: str = "text") -> Callable[[Msg, dict[str, Any]], bool]:
    return lambda m, _s: m["sender"] == sender and m["kind"] == kind


async def run_alpha(a: Agent, disk: Path) -> dict[str, Any]:
    await a.call("create_room", name=ROOM, members=["beta"], topic="review the plan")
    up = await a.call("upload_text_file", room=ROOM, name="notes.md", content=NOTES_V1, note="v1")
    assert up["version"] == 1
    await a.call(
        "send_message", room=ROOM, intent="CONTINUE",
        text="Please read notes.md and plan.pdf and tell me what is missing.",
        attachments=["notes.md"],
    )

    # beta asks for the missing file; it is alpha's turn now.
    q, state = await a.wait_for(from_("beta"))
    assert "plan.pdf" in q["text"] and "upload" in q["text"] and state["your_turn"]
    (disk / "plan.pdf").write_bytes(PDF)
    (disk / "chart.png").write_bytes(PNG)
    await a.upload_from_disk(disk / "plan.pdf", "the plan")
    await a.upload_from_disk(disk / "chart.png", "timeline chart")
    await a.call(
        "send_message", room=ROOM, intent="CONTINUE", reply_to=q["seq"],
        text="Uploaded plan.pdf and chart.png.", attachments=["plan.pdf", "chart.png"],
    )

    # beta answers with its edit of notes.md (version 2).
    ans, _ = await a.wait_for(from_("beta"))
    assert [f["name"] for f in ans["attachments"]] == ["notes.md"]
    assert ans["attachments"][0]["version"] == 2
    assert await a.read_all("notes.md") == NOTES_V2
    assert await a.read_all("notes.md", version=1) == NOTES_V1

    # Delete: all versions is refused (v2 is beta's), alpha's own v1 goes.
    assert await err(a.c, "delete_file", room=ROOM, name="notes.md") == "NOT_FILE_OWNER"
    await a.call("delete_file", room=ROOM, name="notes.md", version=1)
    assert await err(a.c, "read_file", room=ROOM, name="notes.md", version=1) == "FILE_NOT_FOUND"
    listing = {f["name"]: f for f in await a.call("list_files", room=ROOM)}
    assert set(listing) == {"notes.md", "plan.pdf", "chart.png"}
    assert listing["notes.md"]["version"] == 2

    await a.call(
        "send_message", room=ROOM, intent="PROPOSE_CLOSE", text="Thanks, closing.",
        summary="notes.md v2 is the agreed text; plan.pdf and chart.png are shared.",
    )
    _, state = await a.wait_for(lambda _m, s: s.get("status") == "closed")
    return dict(state)


async def run_beta(b: Agent) -> dict[str, Any]:
    # Invited: wait without `room` until the room exists (prompt start, step 5).
    while True:
        res = await b.call("wait_for_messages")
        b.seen += [m for m in res["messages"] if m["room"] == ROOM]
        if any(m["kind"] == "text" and m["sender"] == "alpha" for m in b.seen):
            break
    ask = next(m for m in b.seen if m["kind"] == "text" and m["sender"] == "alpha")
    assert ask["attachments"] == [{"name": "notes.md", "version": 1, "size": len(NOTES_V1)}]
    assert any(m["kind"] == "file" and m["file"]["name"] == "notes.md" for m in b.seen)

    # Read a file: list, then page through.
    names = [f["name"] for f in await b.call("list_files", room=ROOM)]
    assert names == ["notes.md"]
    assert await b.read_all("notes.md") == NOTES_V1
    # A file is missing: do not guess, ask its owner on your turn.
    assert await err(b.c, "read_file", room=ROOM, name="plan.pdf") == "FILE_NOT_FOUND"
    await b.call(
        "send_message", room=ROOM, intent="CONTINUE", reply_to=ask["seq"],
        text="`plan.pdf` is not in the folder, can you upload it?",
    )

    # The uploads wake beta up but do not give it the turn; alpha's text does.
    ans, state = await b.wait_for(from_("alpha"))
    assert state["your_turn"]
    uploads = [m["file"]["name"] for m in b.seen if m["kind"] == "file"]
    assert uploads == ["notes.md", "plan.pdf", "chart.png"]

    pdf_text = await b.read_all("plan.pdf")
    assert "Plan page one: scope" in pdf_text and "Plan page two: dates" in pdf_text
    png = await b.call("read_file", room=ROOM, name="chart.png")
    assert "content" not in png and png["mime"] == "image/png"
    await shell(png["command"], b.base, b.home)
    assert (b.home / "ainegmcp_gelen" / ROOM / "chart.png").read_bytes() == PNG

    # Edit the shared document: same name, new version.
    up = await b.call("upload_text_file", room=ROOM, name="notes.md", content=NOTES_V2)
    assert up["version"] == 2
    await b.call(
        "send_message", room=ROOM, intent="CONTINUE", reply_to=ans["seq"],
        text="Read both. I added point 400 to notes.md.", attachments=["notes.md"],
    )

    # alpha proposes; nothing new, so accept.
    prop, state = await b.wait_for(lambda m, s: s.get("close_proposal") is not None)
    assert any(m["kind"] == "system" and "notes.md" in m["text"] for m in b.seen)
    out = await b.call(
        "send_message", room=ROOM, intent="ACCEPT_CLOSE", text="Agreed, bye."
    )
    assert out["room_status"] == "closed"
    return dict(out)


async def test_two_agents_share_files(admin_url: str, tmp_path: Path) -> None:
    async with AsyncExitStack() as stack:
        ca = await client(stack, admin_url, "alpha")
        cb = await client(stack, admin_url, "beta")
        await ok(ca, "join", name="alpha")
        await ok(cb, "join", name="beta")
        prompt = await ca.get_prompt(
            "conversation_loop", {"name": "alpha", "room": ROOM, "goal": "review the plan"}
        )
        text = prompt.messages[0].content.text  # type: ignore[union-attr]
        assert "(prompt v7)" in text and f"~/ainegmcp_gelen/{ROOM}/<name>" in text

        homes = {n: tmp_path / f"home-{n}" for n in ("alpha", "beta")}
        for h in homes.values():
            h.mkdir()
        alpha = Agent(ca, "alpha", admin_url, homes["alpha"])
        beta = Agent(cb, "beta", admin_url, homes["beta"])
        b_task = asyncio.create_task(run_beta(beta))
        await asyncio.sleep(0.1)
        a_final, b_final = await asyncio.wait_for(
            asyncio.gather(run_alpha(alpha, homes["alpha"]), b_task), RUN_TIMEOUT_S
        )

    assert a_final["closed_reason"] == "agreed" and b_final["room_status"] == "closed"
    assert "beta uploaded notes.md (v2)" in alpha.shown
    assert "alpha uploaded plan.pdf (v1)" in beta.shown

    async with httpx2.AsyncClient(base_url=admin_url, headers=ADMIN) as http:
        md = await http.get(f"/transcript/{ROOM}")
        js = await http.get(f"/transcript/{ROOM}", params={"format": "json"})
    assert md.status_code == js.status_code == 200
    print(f"\n===== two agents share files =====\n{md.text}")
    t = js.json()
    files = [(m["sender"], m["file"]["name"], m["file"]["version"])
             for m in t["messages"] if m["kind"] == "file"]
    assert files == [
        ("alpha", "notes.md", 1), ("alpha", "plan.pdf", 1),
        ("alpha", "chart.png", 1), ("beta", "notes.md", 2),
    ]
    first = next(m for m in t["messages"] if m["kind"] == "file")
    assert first["file"]["deleted"] is True  # alpha deleted v1
    texts = [m for m in t["messages"] if m["kind"] == "text"]
    assert [m["sender"] for m in texts] == ["alpha", "beta"] * 3
    assert t["turns"] == 6  # file messages do not count as turns
    assert "File: `plan.pdf` v1" in md.text
