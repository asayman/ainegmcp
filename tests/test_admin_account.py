"""ADR-013: the admin account (migration 0006, CLI, /watch login and limits)."""

import asyncio
import sqlite3
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from conftest import ADMIN_PASSWORD, ADMIN_USER, agent_token, serve, server_db
from test_watch import _req, _session
from test_watch_accounts import LINK_RE, PASSWORD, _admin_link, _register, _user_id, _user_login

from ainegmcp import __main__ as entry
from ainegmcp import accounts, admin_cli, db
from ainegmcp.db import Database
from ainegmcp.errors import ServiceError
from ainegmcp.service import RESERVED_USERNAMES
from ainegmcp.watch import COOKIE

NEW_PASSWORD = "a long admin password"

# --- migration 0006 -------------------------------------------------------------


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    d = await Database.open(tmp_path / "test.db")
    yield d
    await d.close()


async def test_migration_keeps_old_users_normal(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    before = next(v for v, sql in db._migrations() if "is_admin" in sql) - 1
    for _, sql in db._migrations()[:before]:
        for statement in db._split_sql(sql):
            conn.execute(statement)
    conn.execute(f"PRAGMA user_version = {before}")
    conn.execute(
        "INSERT INTO users (username, password_hash, created_at) VALUES ('ayse', 'x', 't')"
    )
    conn.commit()
    conn.close()
    d = await Database.open(path)
    try:
        assert await d.schema_version() == len(db._migrations())
        async with d.read() as c:
            user = await db.get_user_by_name(c, "ayse")
            assert user is not None and user.is_admin == 0
            assert await db.get_admin(c) is None
    finally:
        await d.close()


async def test_second_admin_is_rejected_by_the_database(database: Database) -> None:
    async with database.transaction() as c:
        first = await db.create_user(c, "boss", "h", is_admin=True)
    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction() as c:
            await db.create_user(c, "boss2", "h", is_admin=True)
    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction() as c:
            await c.execute("UPDATE users SET is_admin = 2 WHERE id = ?", (first.id,))
    async with database.transaction() as c:
        normal = await db.create_user(c, "ayse", "h")
        assert normal.is_admin == 0
        assert (await db.get_admin(c)).id == first.id  # type: ignore[union-attr]


async def test_admin_cannot_claim_or_be_assigned_names(database: Database) -> None:
    async with database.transaction() as c:
        admin = await db.create_user(c, "boss", "h", is_admin=True)
        await c.execute(
            "INSERT INTO agents (name, created_at, last_seen) VALUES ('old', 't', 't')"
        )
        assert await db.claim_agent(c, "new-name", admin.id) is None
        assert await db.get_agent(c, "new-name") is None
        assert await db.assign_agent_owner(c, "old", admin.id) is None
        assert (await db.get_agent(c, "old")).owner_id is None  # type: ignore[union-attr]


# --- CLI ------------------------------------------------------------------------


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The CLI on a temporary database; no developer .env is read."""
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "data" / "cli.db"
    monkeypatch.setenv("AINEG_DB_PATH", str(path))
    yield path


def _passwords(monkeypatch: pytest.MonkeyPatch, *answers: str) -> None:
    it = iter(answers)
    monkeypatch.setattr(admin_cli.getpass, "getpass", lambda prompt="": next(it))


def _admin_of(path: Path) -> db.User | None:
    async def read() -> db.User | None:
        d = await Database.open(path)
        try:
            async with d.read() as c:
                return await db.get_admin(c)
        finally:
            await d.close()

    return asyncio.run(read())


def _add_user(path: Path, username: str) -> None:
    async def write() -> None:
        d = await Database.open(path)
        try:
            async with d.transaction() as c:
                await db.create_user(c, username, "h")
        finally:
            await d.close()

    asyncio.run(write())


def test_cli_create_show_and_password(
    cli: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert admin_cli.main(["show"]) == 0
    assert capsys.readouterr().out.strip() == "no admin"

    _passwords(monkeypatch, ADMIN_PASSWORD, ADMIN_PASSWORD)
    assert admin_cli.main(["create", "boss"]) == 0
    admin = _admin_of(cli)
    assert admin is not None and admin.username == "boss" and admin.is_admin == 1
    assert accounts.verify_password(ADMIN_PASSWORD, admin.password_hash)

    assert admin_cli.main(["show"]) == 0
    shown = capsys.readouterr().out
    assert "boss" in shown and admin.created_at in shown

    _passwords(monkeypatch, NEW_PASSWORD, NEW_PASSWORD)
    assert admin_cli.main(["password"]) == 0
    out = capsys.readouterr()
    assert "restart" in out.out
    changed = _admin_of(cli)
    assert changed is not None and accounts.verify_password(NEW_PASSWORD, changed.password_hash)
    for text in (out.out, out.err, shown):
        assert ADMIN_PASSWORD not in text and NEW_PASSWORD not in text
        assert admin.password_hash not in text and changed.password_hash not in text


@pytest.mark.parametrize(
    ("answers", "expect"),
    [
        ((ADMIN_PASSWORD, ADMIN_PASSWORD + "x"), "differ"),
        (("short", "short"), "12"),
    ],
)
def test_cli_create_refuses_bad_password(
    cli: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    answers: tuple[str, str],
    expect: str,
) -> None:
    _passwords(monkeypatch, *answers)
    assert admin_cli.main(["create", "boss"]) == 1
    assert expect in capsys.readouterr().err
    assert _admin_of(cli) is None


def test_cli_create_refuses_second_admin_and_taken_name(
    cli: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _add_user(cli, "ayse")
    _passwords(monkeypatch)  # no prompt: refused before asking
    assert admin_cli.main(["create", "ayse"]) == 1  # a normal account is not promoted
    assert "another account" in capsys.readouterr().err
    assert admin_cli.main(["create", "Bad Name"]) == 1
    assert _admin_of(cli) is None

    _passwords(monkeypatch, ADMIN_PASSWORD, ADMIN_PASSWORD)
    assert admin_cli.main(["create", "admin"]) == 0  # reserved names are fine here
    _passwords(monkeypatch)
    assert admin_cli.main(["create", "boss2"]) == 1
    assert "admin account exists" in capsys.readouterr().err
    admin = _admin_of(cli)
    assert admin is not None and admin.username == "admin"


def test_cli_password_without_admin(
    cli: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _passwords(monkeypatch)
    assert admin_cli.main(["password"]) == 1
    assert "no admin" in capsys.readouterr().err


def test_main_dispatches_admin_subcommand(
    cli: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["ainegmcp", "admin", "show"])
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 0 and "no admin" in capsys.readouterr().out


# --- /watch -----------------------------------------------------------------------


async def test_admin_login_reaches_admin_page(admin_url: str) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    sid = await _session(admin_url)
    r = await _req(admin_url, "GET", "/watch/admin", sid=sid)
    assert r.status_code == 200
    admin_id = await _user_id(admin_url, ADMIN_USER)
    row = r.text[r.text.index(ADMIN_USER):]
    row = row[: row.index("</tr>")]
    assert "Admin" in row and "/users/" not in row  # no reset or disable button
    assert f"/watch/admin/users/{admin_id}/" not in r.text
    assert "/watch/admin/users/" in r.text  # ayse has them
    # A normal user still gets 404.
    user_sid = (await _user_login(admin_url)).cookies.get(COOKIE)
    assert (await _req(admin_url, "GET", "/watch/admin", sid=user_sid)).status_code == 404


async def test_admin_account_cannot_be_reset_or_disabled(admin_url: str) -> None:
    sid = await _session(admin_url)
    admin_id = await _user_id(admin_url, ADMIN_USER)
    for action in ("reset", "disable"):
        r = await _req(admin_url, "POST", f"/watch/admin/users/{admin_id}/{action}", sid=sid)
        assert r.status_code == 409 and not LINK_RE.search(r.text)
    async with server_db(admin_url).read() as c:
        admin = await db.get_user(c, admin_id)
    assert admin is not None and admin.disabled_at is None
    assert (await _req(admin_url, "GET", "/watch/admin", sid=sid)).status_code == 200
    svc = _service(admin_url)  # the service refuses too
    with pytest.raises(ServiceError):
        await svc.create_link("reset", admin_id)
    with pytest.raises(ServiceError):
        await svc.disable_user(admin_id)


def _service(base: str):
    from conftest import APPS

    return APPS[base].state.runtime.get_service()


async def test_admin_owns_no_agents(admin_url: str) -> None:
    sid = await _session(admin_url)
    admin_id = await _user_id(admin_url, ADMIN_USER)
    assert (await _req(admin_url, "GET", "/watch/agents", sid=sid)).status_code == 404
    r = await _req(admin_url, "POST", "/watch/agents", sid=sid, data={"name": "boss-cc"})
    assert r.status_code == 404
    r = await _req(admin_url, "POST", "/watch/agents/boss-cc/token", sid=sid)
    assert r.status_code == 404
    async with server_db(admin_url).transaction() as c:
        await c.execute("INSERT INTO agents (name, created_at, last_seen) VALUES ('old', 't', 't')")
    r = await _req(
        admin_url, "POST", "/watch/admin/agents", sid=sid,
        data={"name": "old", "user_id": str(admin_id)},
    )
    assert r.status_code == 409
    svc = _service(admin_url)
    for call in (svc.add_agent(admin_id, "boss-cc"), svc.assign_agent(admin_id, "old")):
        with pytest.raises(ServiceError) as err:
            await call
        assert err.value.code == "USER_IS_ADMIN"
    async with server_db(admin_url).read() as c:
        assert (await db.get_agent(c, "old")).owner_id is None  # type: ignore[union-attr]
        assert await db.get_agent(c, "boss-cc") is None


async def test_admin_role_is_read_on_each_request(admin_url: str) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    user_sid = (await _user_login(admin_url)).cookies.get(COOKIE)
    admin_sid = await _session(admin_url)
    assert (await _req(admin_url, "GET", "/watch/admin", sid=user_sid)).status_code == 404
    async with server_db(admin_url).transaction() as c:
        await c.execute("UPDATE users SET is_admin = 0 WHERE username = ?", (ADMIN_USER,))
        await c.execute("UPDATE users SET is_admin = 1 WHERE username = 'ayse'")
    # Same sessions, no new login: the roles follow the database.
    assert (await _req(admin_url, "GET", "/watch/admin", sid=user_sid)).status_code == 200
    assert (await _req(admin_url, "GET", "/watch/admin", sid=admin_sid)).status_code == 404
    r = await _req(admin_url, "POST", "/watch/admin/invites", sid=admin_sid)
    assert r.status_code == 404


@pytest.mark.parametrize("username", sorted(RESERVED_USERNAMES))
async def test_reserved_usernames_are_refused(admin_url: str, username: str) -> None:
    link = await _admin_link(admin_url)
    r = await _register(admin_url, link, username=username)
    assert r.status_code == 400 and "ayrılmış" in r.text
    assert (await _req(admin_url, "GET", link)).status_code == 200  # the link is unused
    assert (await _register(admin_url, link, username=f"{username}x")).status_code == 303


async def test_invite_never_makes_an_admin(admin_url: str) -> None:
    await _register(admin_url, await _admin_link(admin_url))
    async with server_db(admin_url).read() as c:
        user = await db.get_user_by_name(c, "ayse")
        admin = await db.get_admin(c)
    assert user is not None and user.is_admin == 0
    assert admin is not None and admin.username == ADMIN_USER


async def test_watch_without_admin_account_or_token(tmp_path: Path) -> None:
    """Users sign in and the admin pages stay closed when no admin exists."""
    async with serve(tmp_path) as base:
        await agent_token(base, "ayse-cc", owner="ayse")
        async with server_db(base).transaction() as c:
            user = await db.get_user_by_name(c, "ayse")
            await db.set_user_password(c, user.id, accounts.hash_password(PASSWORD))  # type: ignore[union-attr]
        r = await _user_login(base)
        assert r.status_code == 303
        sid = r.cookies.get(COOKIE)
        assert (await _req(base, "GET", "/watch", sid=sid)).status_code == 200
        assert (await _req(base, "GET", "/watch/agents", sid=sid)).status_code == 200
        assert (await _req(base, "GET", "/watch/admin", sid=sid)).status_code == 404
        r = await _req(base, "POST", "/watch/login", data={"token": "a" * 64})
        assert r.status_code == 401 and "set-cookie" not in r.headers
