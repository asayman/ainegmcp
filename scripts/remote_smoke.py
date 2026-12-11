"""Smoke test against a deployed server (Phase 1, task 14; files: Phase 3, task 11).

Runs the scripted parts of T-01 - T-05, T-16 and T-17 with three throwaway
agents and one throwaway room, then the scripted parts of T-11, T-12 and
T-15 in a second room: a 20 MB upload and download through the proxy and
the file error codes. Last, a 60 s long-poll through the proxy.
T-06, T-07, T-13 and T-14 need real agent sessions; see docs/plan/kvm2-trial.md.

Reads AINEG_PUBLIC_URL, AINEG_ADMIN_TOKEN and AINEG_SMOKE_AGENTS from the
environment (ADR-012: no shared access token). AINEG_SMOKE_AGENTS is exactly
six comma-separated `name=token` pairs, used in order for the roles A, B, G
(conversation), FA, FB (files) and LP (long-poll). Tokens are never printed.
Exit code 0 when every check passes.

The agent names are fixed, so a name is held for 120 s after its last activity:
rerun only after a pause of at least 130 s. The six names must be created on
/watch/agents by one user (or assigned to a user by the admin) beforehand.

    uv run python scripts/remote_smoke.py [--skip-longpoll] [--skip-files]
"""

import asyncio
import hashlib
import json
import os
import sys
import time
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client



def _need(key: str) -> str:
    value = os.environ.get(key, "").strip()
    if not value:
        sys.exit(f"missing environment variable {key}")
    return value


def _agents() -> list[tuple[str, str]]:
    pairs = [p.strip() for p in _need("AINEG_SMOKE_AGENTS").split(",") if p.strip()]
    if len(pairs) != 6:
        sys.exit(f"AINEG_SMOKE_AGENTS needs exactly 6 name=token pairs, got {len(pairs)}")
    out = []
    for i, pair in enumerate(pairs, 1):
        name, sep, token = pair.partition("=")
        if not sep or not name.strip() or not token.strip():
            sys.exit(f"AINEG_SMOKE_AGENTS pair {i} is not name=token")
        out.append((name.strip(), token.strip()))
    return out


BASE = _need("AINEG_PUBLIC_URL").rstrip("/")
ADMIN = _need("AINEG_ADMIN_TOKEN")
AGENTS = _agents()
(A, TA), (B, TB), (G, TG), (FA, TFA), (FB, TFB), (LP, TLP) = AGENTS
# Agent names are fixed (held 120 s); room names keep the timestamp.
TS = int(time.time()) % 100000
ROOM = f"smoke-{TS}"
FROOM = f"smokef-{TS}"
BIG_MB = 20  # AINEG_MAX_FILE_MB default
results: list[tuple[str, bool, str]] = []


def record(tid: str, passed: bool, note: str) -> None:
    results.append((tid, passed, note))
    print(f"{tid}: {'PASS' if passed else 'FAIL'} - {note}", flush=True)


async def client(stack: AsyncExitStack, token: str, claim: str | None = None) -> Client:
    headers = {"Authorization": f"Bearer {token}"}
    if claim is not None:
        headers["X-Agent-Name"] = claim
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
        a, b, g = await client(st, TA), await client(st, TB), await client(st, TG)
        for c in (a, b, g):
            await must(c, "list_rooms")  # the token's name auto-joins

        liar = await client(st, TA, claim=B)  # A's token, B's name
        is_error, body = await call(liar, "list_rooms")
        record("NAME_NOT_OWNED", is_error and body.get("code") == "NAME_NOT_OWNED",
               f"A's token + B's X-Agent-Name -> {body.get('code')}")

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


async def files() -> None:
    async with AsyncExitStack() as st:
        a, b = await client(st, TFA), await client(st, TFB)
        await must(b, "list_rooms")  # token auto-join
        await must(a, "create_room", name=FROOM, members=[FB], topic="file smoke")
        await must(b, "wait_for_messages", room=FROOM, timeout_s=1)

        # T-11: inline text upload, file message, turn unchanged, read back.
        await must(a, "upload_text_file", room=FROOM, name="notes.md", content="# v1\n")
        got = await must(b, "wait_for_messages", room=FROOM, timeout_s=5)
        fmsg = [m for m in got["messages"] if m["kind"] == "file"]
        turn = got["rooms"][FROOM]["your_turn"]
        text = (await must(b, "read_file", room=FROOM, name="notes.md"))["content"]
        record("T-11", bool(fmsg) and not turn and text == "# v1\n",
               f"file message={bool(fmsg)}, beta turn={turn}, read ok={text == '# v1' + chr(10)}")

        # T-12 path through the proxy: 20 MB ticket upload and download.
        data = os.urandom(BIG_MB * 2**20)
        req = await must(a, "request_upload", room=FROOM, name="big.bin", size=len(data))
        async with httpx2.AsyncClient(timeout=900) as h:
            t0 = time.monotonic()
            up = await h.put(req["upload_url"], content=data)
            t_up = time.monotonic() - t0
            again = await h.put(req["upload_url"], content=b"x")
            link = await must(b, "read_file", room=FROOM, name="big.bin")
            t0 = time.monotonic()
            down = await h.get(link["download_url"])
            t_down = time.monotonic() - t0
            same = hashlib.sha256(down.content).digest() == hashlib.sha256(data).digest()
            record("T-12", up.status_code == 201 and down.status_code == 200 and same,
                   f"{BIG_MB} MB up {up.status_code} in {t_up:.1f}s, down {down.status_code} "
                   f"in {t_down:.1f}s, same bytes={same}")

            # T-15: version, size, name, used ticket, someone else's file.
            v2 = await must(a, "upload_text_file", room=FROOM, name="notes.md", content="# v2\n")
            is_err, big = await call(a, "request_upload", room=FROOM, name="huge.bin", size=60 * 2**20)
            is_err2, bad = await call(a, "upload_text_file", room=FROOM, name="../x", content="x")
            is_err3, owner = await call(b, "delete_file", room=FROOM, name="notes.md")
            ticket = again.json().get("code") if again.status_code == 410 else again.status_code
            codes = [v2["version"], big.get("code") if is_err else "OK",
                     bad.get("code") if is_err2 else "OK", ticket,
                     owner.get("code") if is_err3 else "OK"]
            want = [2, "TOO_LARGE", "INVALID_FILENAME", "TICKET_INVALID", "NOT_FILE_OWNER"]
            record("T-15", codes == want, f"{codes}")

        # Leave no bytes behind, then close the room.
        await must(a, "delete_file", room=FROOM, name="big.bin")
        await must(a, "delete_file", room=FROOM, name="notes.md")
        await must(a, "send_message", room=FROOM, text="done", intent="PROPOSE_CLOSE", summary="file smoke")
        await must(b, "send_message", room=FROOM, text="ok", intent="ACCEPT_CLOSE")


async def longpoll() -> None:
    async with AsyncExitStack() as st:
        c = await client(st, TLP)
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
        r = await h.post("/mcp", headers={"Authorization": "Bearer aineg_bogus_" + "0" * 32})
        record("unknown-token", r.status_code == 401, f"bogus bearer POST /mcp -> {r.status_code}")
    await conversation()
    async with httpx2.AsyncClient(base_url=BASE, timeout=20) as h:
        r1 = await h.get(f"/transcript/{ROOM}", headers={"Authorization": f"Bearer {TA}"})
        r2 = await h.get(f"/transcript/{ROOM}", headers={"Authorization": f"Bearer {ADMIN}"})
        record("T-17", (r1.status_code, r2.status_code) == (403, 200), f"agent token {r1.status_code}, admin {r2.status_code}")
    if "--skip-files" not in sys.argv:
        await files()
    if "--skip-longpoll" not in sys.argv:
        await longpoll()
    print(f"rooms: {ROOM}, {FROOM}")
    return 0 if all(p for _, p, _ in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
