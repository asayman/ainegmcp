"""Task 15 cross-user trial. Runs inside the app container; never prints secrets.

Creates users trial-u1..u3-<n> (one agent each) and smoke-<n> with 6 agents,
runs a cross-user room between u1 and u2 agents, checks /watch visibility,
writes AINEG_SMOKE_AGENTS to /tmp/smk (container fs) for remote_smoke.py.

Signs in to /watch as the admin account (ADR-013): set AINEG_TRIAL_ADMIN_USER
and AINEG_TRIAL_ADMIN_PASSWORD (create the account with
`python -m ainegmcp admin create <name>` first).
"""

import asyncio
import json
import os
import re
import secrets
import sys
import time
from contextlib import AsyncExitStack
from urllib.parse import urlparse

import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

BASE = os.environ["AINEG_PUBLIC_URL"].rstrip("/")
ADMIN_USER = os.environ.get("AINEG_TRIAL_ADMIN_USER", "")
ADMIN_PASSWORD = os.environ.get("AINEG_TRIAL_ADMIN_PASSWORD", "")
u = urlparse(BASE)
ORIGIN = f"{u.scheme}://{u.netloc}"
TS = int(time.time()) % 100000
ROOM = f"cross-{TS}"
results = []


def record(tid, ok, note):
    results.append(ok)
    print(f"{tid}: {'PASS' if ok else 'FAIL'} - {note}", flush=True)


def web():
    return httpx2.AsyncClient(base_url=BASE, timeout=30, headers={"Origin": ORIGIN}, follow_redirects=False)


async def invite(admin):
    r = await admin.post("/watch/admin/invites")
    m = re.search(r"/watch/join/([A-Za-z0-9_\-]+)", r.text)
    assert r.status_code == 200 and m, f"invite {r.status_code}"
    return m.group(1)


async def register(admin, username, agents):
    link = await invite(admin)
    pw = secrets.token_urlsafe(18)
    c = web()
    r = await c.post(f"/watch/join/{link}", data={"username": username, "password": pw, "password_confirm": pw})
    assert r.status_code in (200, 303), f"register {username} {r.status_code}"
    if "aineg_watch" not in c.cookies:
        r = await c.post("/watch/login", data={"username": username, "password": pw})
        assert "aineg_watch" in c.cookies, f"login {username} {r.status_code}"
    tokens = {}
    for name in agents:
        r = await c.post("/watch/agents", data={"name": name})
        assert r.status_code == 200, f"add {name} {r.status_code}"
        r = await c.post(f"/watch/agents/{name}/token")
        m = re.search(r"aineg_[A-Za-z0-9_\-]+", r.text)
        assert r.status_code == 200 and m, f"token {name} {r.status_code}"
        tokens[name] = m.group(0)
    return c, tokens


async def mcp(stack, token):
    http = await stack.enter_async_context(
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=90))
    return await stack.enter_async_context(
        Client(streamable_http_client(f"{BASE}/mcp", http_client=http), mode="auto"))


async def must(c, tool, **args):
    r = await c.call_tool(tool, args)
    body = json.loads(r.content[0].text)
    assert not r.is_error, body
    return body


async def main():
    if not ADMIN_USER or not ADMIN_PASSWORD:
        print("set AINEG_TRIAL_ADMIN_USER and AINEG_TRIAL_ADMIN_PASSWORD "
              "(the admin account, see ADR-013)", file=sys.stderr)
        return 2
    admin = web()
    r = await admin.post("/watch/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    record("admin-login", "aineg_watch" in admin.cookies, f"{r.status_code}")

    a1, b1, g1 = f"t1-alpha-{TS}", f"t2-beta-{TS}", f"t3-gamma-{TS}"
    u1, t1 = await register(admin, f"trial-u1-{TS}", [a1])
    u2, t2 = await register(admin, f"trial-u2-{TS}", [b1])
    u3, t3 = await register(admin, f"trial-u3-{TS}", [g1])
    smk = [f"smk-{r}-{TS}" for r in ("a", "b", "g", "fa", "fb", "lp")]
    _, ts = await register(admin, f"smoke-{TS}", smk)
    record("register", True, "4 users, 9 agent tokens via invite links")

    fid = None
    async with AsyncExitStack() as st:
        a, b, g = await mcp(st, t1[a1]), await mcp(st, t2[b1]), await mcp(st, t3[g1])
        for c in (a, b, g):
            await must(c, "list_rooms")
        await must(a, "create_room", name=ROOM, members=[b1], topic="cross-user trial")
        await must(b, "wait_for_messages", room=ROOM, timeout_s=1)
        up = await must(a, "upload_text_file", room=ROOM, name="plan.md", content="# plan\n")
        fid = up["file_id"]
        await must(a, "send_message", room=ROOM, text="hello from u1", intent="CONTINUE")
        got = await must(b, "wait_for_messages", room=ROOM, timeout_s=10)
        seen = any(m.get("text") == "hello from u1" for m in got["messages"])
        await must(b, "send_message", room=ROOM, text="hi from u2", intent="CONTINUE")
        await must(a, "send_message", room=ROOM, text="done", intent="PROPOSE_CLOSE", summary="cross trial")
        out = await must(b, "send_message", room=ROOM, text="ok", intent="ACCEPT_CLOSE")
        record("cross-room", seen and out.get("room_status") == "closed",
               f"u2 agent saw u1 message={seen}, closed={out.get('room_status')}")

    paths = [f"/watch/rooms/{ROOM}", f"/watch/rooms/{ROOM}/files/{fid}", f"/watch/rooms/{ROOM}/events"]
    for label, c in (("u1", u1), ("u2", u2), ("u3", u3), ("admin", admin)):
        listed = ROOM in (await c.get("/watch")).text
        codes = []
        for p in paths:
            if p.endswith("/events"):
                async with c.stream("GET", p) as s:
                    codes.append(s.status_code)
            else:
                codes.append((await c.get(p)).status_code)
        want = (False, [404, 404, 404]) if label == "u3" else (True, [200, 200, 200])
        record(f"view-{label}", (listed, codes) == want, f"listed={listed}, room/file/sse={codes}")

    with open("/tmp/smk", "w") as f:
        f.write(",".join(f"{n}={ts[n]}" for n in smk))
    os.chmod("/tmp/smk", 0o600)

    # Disable the three trial users; their tokens must stop working.
    page = (await admin.get("/watch/admin")).text
    for name, tok in ((f"trial-u1-{TS}", t1[a1]), (f"trial-u2-{TS}", t2[b1]), (f"trial-u3-{TS}", t3[g1])):
        m = re.search(re.escape(name) + r".*?/watch/admin/users/(\d+)/disable", page, re.S)
        if not m:
            record(f"disable-{name}", False, "user id not found on admin page")
            continue
        r = await admin.post(f"/watch/admin/users/{m.group(1)}/disable")
        async with httpx2.AsyncClient(timeout=20) as h:
            r2 = await h.post(f"{BASE}/mcp", headers={"Authorization": f"Bearer {tok}"})
        record(f"disable-{name}", r.status_code == 200 and r2.status_code == 401, f"admin {r.status_code}, token -> {r2.status_code}")
    print(f"room: {ROOM}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
