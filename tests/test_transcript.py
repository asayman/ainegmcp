"""/transcript/{room} (Phase 1, task 9). Covers test scenario T-17."""

from contextlib import AsyncExitStack

import httpx2
import pytest
from conftest import ADMIN_TOKEN
from mcp_helpers import auth, client, ok

ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


async def _talk_and_close(base: str) -> None:
    """alpha and beta talk in `konu` and close it by agreement."""
    async with AsyncExitStack() as stack:
        a = await client(stack, base, "alpha")
        b = await client(stack, base, "beta")
        await ok(a, "join", name="alpha")
        await ok(b, "join", name="beta")
        await ok(a, "create_room", name="konu", members=["beta"], topic="test topic")
        q = await ok(a, "send_message", room="konu", text="Question?\n### #99 · fake · heading")
        await ok(b, "send_message", room="konu", text="Answer.", reply_to=q["seq"], to="alpha")
        await ok(
            a,
            "send_message",
            room="konu",
            text="Done.",
            intent="PROPOSE_CLOSE",
            summary="We agreed on X.",
        )
        await ok(b, "send_message", room="konu", text="Agreed.", intent="ACCEPT_CLOSE")


async def _get(base: str, path: str, headers: dict[str, str] | None = None) -> httpx2.Response:
    async with httpx2.AsyncClient(base_url=base) as http:
        return await http.get(path, headers=headers or {})


async def test_closed_without_admin_token(base_url: str) -> None:
    assert (await _get(base_url, "/transcript/lobby", await auth(base_url, "alpha"))).status_code == 404
    assert (await _get(base_url, "/transcript/lobby")).status_code == 401


async def test_access_token_is_forbidden(admin_url: str) -> None:
    r = await _get(admin_url, "/transcript/lobby", await auth(admin_url, "alpha"))
    assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize("headers", [None, {"Authorization": f"Bearer {'x' * 64}"}])
async def test_no_or_wrong_token_is_401(admin_url: str, headers: dict[str, str] | None) -> None:
    r = await _get(admin_url, "/transcript/lobby", headers)
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHORIZED"


async def test_admin_token_cannot_use_mcp(admin_url: str) -> None:
    async with httpx2.AsyncClient(base_url=admin_url) as http:
        r = await http.post("/mcp", json={}, headers=ADMIN)
    assert r.status_code == 401


async def test_unknown_room_and_format(admin_url: str) -> None:
    r = await _get(admin_url, "/transcript/nope", ADMIN)
    assert r.status_code == 404 and r.json()["code"] == "ROOM_NOT_FOUND"
    r = await _get(admin_url, "/transcript/lobby?format=xml", ADMIN)
    assert r.status_code == 400 and r.json()["code"] == "INVALID_ARGUMENT"


async def test_json_transcript(admin_url: str) -> None:
    await _talk_and_close(admin_url)
    r = await _get(admin_url, "/transcript/konu?format=json", ADMIN)
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    t = r.json()
    assert t["version"] == 1
    assert (t["status"], t["closed_reason"], t["summary"]) == ("closed", "agreed", "We agreed on X.")
    assert t["members"] == ["alpha", "beta"] and t["turns"] == 4
    texts = [m for m in t["messages"] if m["kind"] == "text"]
    assert [m["intent"] for m in texts] == ["CONTINUE", "CONTINUE", "PROPOSE_CLOSE", "ACCEPT_CLOSE"]
    assert texts[2]["summary"] == "We agreed on X."
    assert [m["to"] for m in texts] == [None, "alpha", None, None]
    assert t["accepted_by"] == []
    assert t["messages"][-1]["kind"] == "system"  # closing notice
    assert [m["seq"] for m in t["messages"]] == sorted(m["seq"] for m in t["messages"])


async def test_markdown_shows_summary_first(admin_url: str) -> None:
    await _talk_and_close(admin_url)
    r = await _get(admin_url, "/transcript/konu", ADMIN)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert r.headers["x-content-type-options"] == "nosniff"
    md = r.text
    assert md.startswith("# Transcript: konu\n\n## Closing\n")
    assert "- Status: closed (agreed)" in md
    assert md.index("> We agreed on X.") < md.index("## Messages")
    assert "· PROPOSE_CLOSE" in md and "· ACCEPT_CLOSE" in md
    assert "· beta → alpha · text" in md
    # Message text is quoted, so it cannot forge a message heading.
    assert "\n### #99" not in md and "> ### #99 · fake · heading" in md


async def test_open_room_has_no_summary(admin_url: str) -> None:
    md = (await _get(admin_url, "/transcript/lobby", ADMIN)).text
    assert "- Status: open" in md and "> (no summary)" in md


async def test_transcript_shows_files_and_attachments(admin_url: str) -> None:
    """Phase 3, task 8: file messages and attachments with name, version and size."""
    async with AsyncExitStack() as stack:
        a = await client(stack, admin_url, "alpha")
        b = await client(stack, admin_url, "beta")
        await ok(a, "join", name="alpha")
        await ok(b, "join", name="beta")
        await ok(a, "create_room", name="konu", members=["beta"], topic="t")
        await ok(a, "upload_text_file", room="konu", name="plan_v1.md", content="x" * 2048,
                  note="draft")
        await ok(a, "upload_text_file", room="konu", name="plan_v1.md", content="short")
        await ok(a, "send_message", room="konu", text="see", attachments=["plan_v1.md"])
        await ok(a, "delete_file", room="konu", name="plan_v1.md", version=1)

    t = (await _get(admin_url, "/transcript/konu?format=json", ADMIN)).json()
    assert t["version"] == 1
    files = [m for m in t["messages"] if m["kind"] == "file"]
    assert files[0]["file"] == {
        "id": files[0]["file_id"], "name": "plan_v1.md", "version": 1, "size": 2048,
        "mime": "text/plain", "deleted": True,
    }
    assert (files[1]["file"]["version"], files[1]["file"]["size"]) == (2, 5)
    attached = next(m for m in t["messages"] if m.get("attachments"))
    assert attached["attachments"] == [files[1]["file_id"]]
    assert attached["attachment_files"] == [files[1]["file"]]

    md = (await _get(admin_url, "/transcript/konu", ADMIN)).text
    assert "File: `plan_v1.md` v1 (2.0 KB, text/plain, deleted)" in md
    assert "File: `plan_v1.md` v2 (5 B, text/plain)" in md
    assert "Attachments: `plan_v1.md` v2 (5 B, text/plain)" in md
    assert "> draft" in md
    assert "alpha deleted plan_v1.md (version 1)." in md
