"""Smoke test against a deployed server (Phase 1, task 14).

Runs the scripted parts of T-01 - T-05, T-16 and T-17 with three throwaway
agents and one throwaway room, then a 60 s long-poll through the proxy.
T-06 and T-07 need real agent sessions; see docs/plan/kvm2-trial.md.

Reads AINEG_PUBLIC_URL, AINEG_ACCESS_TOKEN and AINEG_ADMIN_TOKEN from the
environment. Tokens are never printed. Exit code 0 when every check passes.

    uv run python scripts/remote_smoke.py [--skip-longpoll]
"""

import asyncio
import json
import os
import sys
import time
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

BASE = os.environ["AINEG_PUBLIC_URL"].rstrip("/")
ACCESS = os.environ["AINEG_ACCESS_TOKEN"]
ADMIN = os.environ["AINEG_ADMIN_TOKEN"]
# Names are held for 120 s after the last activity, so every run uses new ones.
TS = int(time.time()) % 100000
ROOM = f"smoke-{TS}"
A, B, G = f"sa-{TS}", f"sb-{TS}", f"sg-{TS}"
results: list[tuple[str, bool, str]] = []


def record(tid: str, passed: bool, note: str) -> None:
    results.append((tid, passed, note))
    print(f"{tid}: {'PASS' if passed else 'FAIL'} - {note}", flush=True)


async def client(stack: AsyncExitStack, name: str) -> Client:
    headers = {"Authorization": f"Bearer {ACCESS}", "X-Agent-Name": name}
    http = await stack.enter_async_context(httpx2.AsyncClient(headers=headers, timeout=90))
    transport = streamable_http_client(f"{BASE}/mcp", http_client=http)
    return await stack.enter_async_context(Client(transport, mode="auto"))


async def call(c: Client, tool: str, **args: Any) -> tuple[bool, Any]:
    r = await c.call_tool(tool, args)
    return bool(r.is_error), json.loads(r.content[0].text)  # type: ignore[union-attr]


async def must(c: Client, tool: str, **args: Any) -> Any:
    is_error, body = await call(c, tool, **args)
    assert not is_error, body
    return body


async def conversation() -> None:
    async with AsyncExitStack() as st:
        a, b, g = await client(st, A), await client(st, B), await client(st, G)
        for c in (a, b, g):
            await must(c, "list_rooms")  # X-Agent-Name auto-join

        await must(a, "create_room", name=ROOM, members=[B], topic="deploy smoke")
        hist = await must(b, "read_history", room=ROOM)
        lobby = await must(a, "read_history", room="lobby")
        in_room = any(m["sender"] == "system" for m in hist["messages"])
        in_lobby = any(ROOM in (m.get("text") or "") for m in lobby["messages"])
        record("T-02", in_room and not in_lobby, f"invite in room={in_room}, in lobby={in_lobby}")

        await must(b, "wait_for_messages", room=ROOM, timeout_s=1)
        waiter = asyncio.create_task(call(b, "wait_for_messages", room=ROOM, timeout_s=30))
        await asyncio.sleep(1.0)
        t0 = time.monotonic()
        await must(a, "send_message", room=ROOM, text="q1?", intent="CONTINUE")
        _, woke = await waiter
        lat = time.monotonic() - t0
        seen = any(m.get("text") == "q1?" for m in woke["messages"])
        record("T-03", seen and lat < 2.0, f"long-poll woke after {lat:.2f}s, message seen={seen}")

        is_error, body = await call(a, "send_message", room=ROOM, text="again", intent="CONTINUE")
        record("T-04", is_error and body.get("code") == "NOT_YOUR_TURN", f"second send -> {body.get('code')}")

        await must(b, "send_message", room=ROOM, text="a1", intent="CONTINUE")
        await must(a, "send_message", room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="smoke")
        out = await must(b, "send_message", room=ROOM, text="ok", intent="ACCEPT_CLOSE")
        record("T-05", out.get("room_status") == "closed", f"propose + accept -> {out.get('closed_reason')}")

        codes = []
        for tool, args in (
            ("read_history", {"room": ROOM}),
            ("wait_for_messages", {"room": ROOM, "timeout_s": 1}),
            ("send_message", {"room": ROOM, "text": "x", "intent": "CONTINUE"}),
        ):
            is_error, body = await call(g, tool, **args)
            codes.append(body.get("code") if is_error else "OK")
        rooms = [r["name"] for r in await must(g, "list_rooms")]
        record("T-16", codes == ["NOT_MEMBER"] * 3 and ROOM not in rooms, f"outsider {codes}, rooms={rooms}")


async def longpoll() -> None:
    async with AsyncExitStack() as st:
        c = await client(st, f"lp-{TS}")
        t0 = time.monotonic()
        body = await must(c, "wait_for_messages", room="lobby", timeout_s=60)
        took = time.monotonic() - t0
        record("wait-60s", body["timed_out"] and took >= 59, f"returned after {took:.1f}s")


async def main() -> int:
    async with httpx2.AsyncClient(base_url=BASE, timeout=20) as h:
        r = await h.get("/healthz")
        record("healthz", r.status_code == 200, f"{r.status_code}")
        r = await h.post("/mcp")
        record("T-01", r.status_code == 401, f"no token POST /mcp -> {r.status_code}")
    await conversation()
    async with httpx2.AsyncClient(base_url=BASE, timeout=20) as h:
        r1 = await h.get(f"/transcript/{ROOM}", headers={"Authorization": f"Bearer {ACCESS}"})
        r2 = await h.get(f"/transcript/{ROOM}", headers={"Authorization": f"Bearer {ADMIN}"})
        record("T-17", (r1.status_code, r2.status_code) == (403, 200), f"access {r1.status_code}, admin {r2.status_code}")
    if "--skip-longpoll" not in sys.argv:
        await longpoll()
    print(f"room: {ROOM}")
    return 0 if all(p for _, p, _ in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
