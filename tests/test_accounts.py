"""Phase 4 task 10: accounts schema (migration 0005), repository functions, hashes."""

import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ainegmcp import accounts, db
from ainegmcp.db import Database


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    d = await Database.open(tmp_path / "data" / "test.db")
    yield d
    await d.close()


def _at(seconds: int) -> str:
    return db.stamp(datetime.now(UTC) + timedelta(seconds=seconds))


async def _user(d: Database, username: str = "ayse") -> db.User:
    async with d.transaction() as c:
        return await db.create_user(c, username, accounts.hash_password("correct horse battery"))


# --- migration ----------------------------------------------------------------


def _accounts_version() -> int:
    return next(v for v, sql in db._migrations() if "CREATE TABLE users" in sql)


async def test_migration_on_empty_db(database: Database) -> None:
    assert await database.schema_version() == len(db._migrations())
    async with database.read() as c:
        for table in ("users", "invites", "agent_tokens"):
            row = await db._one(c, "SELECT count(*) FROM " + table)
            assert row[0] == 0
        system = await db.get_agent(c, db.SYSTEM_AGENT)
        assert system is not None and system.owner_id is None


async def test_migration_keeps_old_names_unowned(tmp_path: Path) -> None:
    """A database from before accounts opens with 0005; its names have no owner."""
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    before = _accounts_version() - 1
    for _, sql in db._migrations()[:before]:
        for statement in db._split_sql(sql):
            conn.execute(statement)
    conn.execute(f"PRAGMA user_version = {before}")
    now = "2026-12-12T00:00:00.000Z"
    for name in ("alpha", "beta"):
        conn.execute(
            "INSERT INTO agents (name, about, created_at, last_seen) VALUES (?, 'x', ?, ?)",
            (name, now, now),
        )
    conn.execute(
        "INSERT INTO rooms (name, kind, turn_policy, created_by, created_at) "
        "VALUES ('r1', 'conversation', 'alternate', 'alpha', ?)",
        (now,),
    )
    conn.commit()
    conn.close()

    d = await Database.open(path)
    try:
        assert await d.schema_version() == len(db._migrations())
        async with d.read() as c:
            agents = await db.list_agents(c)
            assert [(a.name, a.about, a.owner_id) for a in agents] == [
                ("alpha", "x", None),
                ("beta", "x", None),
            ]
            assert [a.name for a in await db.list_unowned_agents(c)] == ["alpha", "beta"]
            assert (await db.get_room(c, "r1")) is not None
    finally:
        await d.close()


# --- passwords and token hashes -----------------------------------------------


def test_password_hash_verifies_right_and_rejects_wrong() -> None:
    stored = accounts.hash_password("correct horse battery")
    assert stored.startswith("scrypt$16384$8$1$")
    assert "correct horse battery" not in stored
    assert accounts.verify_password("correct horse battery", stored)
    assert not accounts.verify_password("correct horse batterY", stored)
    assert not accounts.verify_password("", stored)


def test_password_hash_uses_fresh_salt() -> None:
    a = accounts.hash_password("same password here")
    b = accounts.hash_password("same password here")
    assert a != b
    assert accounts.verify_password("same password here", a)
    assert accounts.verify_password("same password here", b)


@pytest.mark.parametrize(
    "stored",
    [
        "",
        "plain text",
        "bcrypt$16384$8$1$00$00",
        "scrypt$16384$8$1$zz$00",
        "scrypt$16384$8$1$$00",
        "scrypt$x$8$1$00$00",
        "scrypt$1$8$1$00$00",
        "scrypt$1073741824$8$1$00$00",
        "scrypt$16384$8$1$00",
    ],
)
def test_malformed_password_hash_never_matches(stored: str) -> None:
    assert not accounts.verify_password("anything at all", stored)


def test_agent_token_format_and_hash() -> None:
    token = accounts.new_agent_token()
    assert token.startswith("aineg_")
    assert len(token) >= len("aineg_") + 43  # 32 bytes, base64url
    assert token != accounts.new_agent_token()
    digest = accounts.token_hash(token)
    assert len(digest) == 64 and token not in digest
    assert digest == accounts.token_hash(token)


# --- users ----------------------------------------------------------------------


async def test_user_create_get_and_unique_name(database: Database) -> None:
    user = await _user(database)
    async with database.read() as c:
        assert (await db.get_user(c, user.id)) == user
        assert (await db.get_user_by_name(c, "ayse")) == user
        assert await db.get_user_by_name(c, "nobody") is None
    with pytest.raises(sqlite3.IntegrityError):
        await _user(database, "ayse")


async def test_set_password(database: Database) -> None:
    user = await _user(database)
    async with database.transaction() as c:
        await db.set_user_password(c, user.id, accounts.hash_password("another long secret"))
        stored = (await db.get_user(c, user.id)).password_hash
    assert accounts.verify_password("another long secret", stored)
    assert not accounts.verify_password("correct horse battery", stored)


# --- invites --------------------------------------------------------------------


async def test_invite_used_once(database: Database) -> None:
    h = accounts.token_hash(accounts.new_link_token())
    async with database.transaction() as c:
        await db.create_invite(c, h, purpose="register", expires_at=_at(3600))
    async with database.read() as c:
        assert (await db.get_open_invite(c, h, "register")) is not None
        assert await db.get_open_invite(c, h, "reset") is None
    async with database.transaction() as c:
        assert await db.use_invite(c, h, "reset") is None
        used = await db.use_invite(c, h, "register")
        assert used is not None and used.used_at is not None
        assert await db.use_invite(c, h, "register") is None
        assert await db.get_open_invite(c, h, "register") is None


async def test_expired_invite_rejected(database: Database) -> None:
    h = accounts.token_hash("expired")
    async with database.transaction() as c:
        await db.create_invite(c, h, purpose="register", expires_at=_at(-1))
        assert await db.get_open_invite(c, h, "register") is None
        assert await db.use_invite(c, h, "register") is None


async def test_reset_invite_needs_user(database: Database) -> None:
    user = await _user(database)
    async with database.transaction() as c:
        invite = await db.create_invite(
            c, "h1", purpose="reset", expires_at=_at(3600), user_id=user.id
        )
        assert invite.user_id == user.id
    for purpose, user_id in (("reset", None), ("register", user.id), ("other", None)):
        with pytest.raises(sqlite3.IntegrityError):
            async with database.transaction() as c:
                await db.create_invite(
                    c, "h2", purpose=purpose, expires_at=_at(3600), user_id=user_id
                )


# --- agent names --------------------------------------------------------------


async def test_claim_agent_name(database: Database) -> None:
    ayse = await _user(database, "ayse")
    mert = await _user(database, "mert")
    async with database.transaction() as c:
        await db.upsert_agent(c, "legacy")  # registered before accounts: unowned
        claimed = await db.claim_agent(c, "ayse-cc", ayse.id)
        assert claimed is not None and claimed.owner_id == ayse.id
        assert await db.claim_agent(c, "ayse-cc", mert.id) is None
        assert await db.claim_agent(c, "ayse-cc", ayse.id) is None
        assert await db.claim_agent(c, "legacy", mert.id) is None
        assert await db.claim_agent(c, db.SYSTEM_AGENT, mert.id) is None
        assert (await db.get_agent(c, "legacy")).owner_id is None
        assert [a.name for a in await db.list_owned_agents(c, ayse.id)] == ["ayse-cc"]
        assert await db.list_owned_agents(c, mert.id) == []


async def test_admin_assigns_only_unowned_name(database: Database) -> None:
    ayse = await _user(database, "ayse")
    mert = await _user(database, "mert")
    async with database.transaction() as c:
        await db.upsert_agent(c, "legacy")
        await db.claim_agent(c, "ayse-cc", ayse.id)
        assigned = await db.assign_agent_owner(c, "legacy", mert.id)
        assert assigned is not None and assigned.owner_id == mert.id
        assert await db.assign_agent_owner(c, "legacy", ayse.id) is None
        assert await db.assign_agent_owner(c, "ayse-cc", mert.id) is None
        assert await db.assign_agent_owner(c, db.SYSTEM_AGENT, mert.id) is None
        assert await db.assign_agent_owner(c, "missing", mert.id) is None
        assert await db.list_unowned_agents(c) == []


# --- agent tokens -------------------------------------------------------------


async def _agent_with_token(d: Database) -> tuple[db.User, str]:
    user = await _user(d)
    token = accounts.new_agent_token()
    async with d.transaction() as c:
        await db.claim_agent(c, "ayse-cc", user.id)
        await db.issue_agent_token(c, accounts.token_hash(token), "ayse-cc")
    return user, token


async def test_token_stores_only_hash_and_resolves_agent(database: Database) -> None:
    _, token = await _agent_with_token(database)
    async with database.read() as c:
        rows = await db._all(c, "SELECT * FROM agent_tokens")
        assert len(rows) == 1
        assert all(token not in str(value) for value in tuple(rows[0]))
        agent = await db.agent_for_token(c, accounts.token_hash(token))
        assert agent is not None and agent.name == "ayse-cc"
        assert await db.agent_for_token(c, accounts.token_hash("aineg_unknown")) is None
        assert await db.agent_for_token(c, token) is None  # plain text is not a key


async def test_second_live_token_rejected_by_index(database: Database) -> None:
    await _agent_with_token(database)
    with pytest.raises(sqlite3.IntegrityError):
        async with database.transaction() as c:
            await c.execute(
                "INSERT INTO agent_tokens (token_hash, agent_name, created_at) VALUES (?, ?, ?)",
                ("other", "ayse-cc", db.utcnow()),
            )


async def test_rotation_revokes_old_token(database: Database) -> None:
    _, old = await _agent_with_token(database)
    new = accounts.new_agent_token()
    async with database.transaction() as c:
        await db.issue_agent_token(c, accounts.token_hash(new), "ayse-cc")
    async with database.read() as c:
        assert await db.agent_for_token(c, accounts.token_hash(old)) is None
        assert (await db.agent_for_token(c, accounts.token_hash(new))).name == "ayse-cc"
        live = await db.live_agent_token(c, "ayse-cc")
        assert live is not None and live.token_hash == accounts.token_hash(new)


async def test_revoke_and_touch_token(database: Database) -> None:
    _, token = await _agent_with_token(database)
    h = accounts.token_hash(token)
    async with database.transaction() as c:
        await db.touch_agent_token(c, h)
        assert (await db.live_agent_token(c, "ayse-cc")).last_used_at is not None
        assert await db.revoke_agent_token(c, "ayse-cc")
        assert not await db.revoke_agent_token(c, "ayse-cc")
        assert await db.agent_for_token(c, h) is None
        assert await db.live_agent_token(c, "ayse-cc") is None


async def test_disabled_user_tokens_stop_working(database: Database) -> None:
    user, token = await _agent_with_token(database)
    async with database.transaction() as c:
        assert await db.disable_user(c, user.id) == 1
        first = (await db.get_user(c, user.id)).disabled_at
        assert first is not None
        assert await db.disable_user(c, user.id) == 0
        assert (await db.get_user(c, user.id)).disabled_at == first
        assert await db.agent_for_token(c, accounts.token_hash(token)) is None


async def test_token_of_unowned_name_does_not_resolve(database: Database) -> None:
    """A token row for a name without owner (should not happen) gives no agent."""
    async with database.transaction() as c:
        await db.upsert_agent(c, "legacy")
        await db.issue_agent_token(c, "h-legacy", "legacy")
        assert await db.agent_for_token(c, "h-legacy") is None
