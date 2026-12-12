"""Admin account CLI (ADR-013): `python -m ainegmcp admin create|password|show`.

The admin account is opened only from the server shell. Passwords are read
with `getpass` (twice) and never printed; neither is the hash. The CLI uses
the same database as the server (`AINEG_DB_PATH`, from the environment or
`.env`) and needs none of the server's other settings.

The CLI is a separate process: sessions in the running server's memory end
only when the app restarts.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sqlite3
import sys
from pathlib import Path

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from ainegmcp import accounts, db
from ainegmcp.config import Settings
from ainegmcp.errors import ServiceError
from ainegmcp.service import NAME_RE, Service

EXIT_OK = 0
EXIT_REFUSED = 1


class _DbSettings(BaseSettings):
    """Only the database path, read like `config.Settings` reads it."""

    model_config = SettingsConfigDict(
        env_prefix="AINEG_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    db_path: Path = Settings.model_fields["db_path"].default


class Refused(Exception):
    """The command did nothing. The message says why; it never holds a secret."""


def _db_path() -> Path:
    try:
        return _DbSettings().db_path
    except ValidationError:
        raise Refused("invalid configuration: AINEG_DB_PATH") from None


def _read_password() -> str:
    first = getpass.getpass("Admin password: ")
    second = getpass.getpass("Admin password again: ")
    if first != second:
        raise Refused("the two passwords differ; nothing changed")
    try:
        Service._check_password(first)
    except ServiceError as err:
        raise Refused(f"{err.message} Nothing changed.") from None
    return first


async def _create(path: Path, username: str) -> str:
    if not NAME_RE.match(username):
        raise Refused("the username must match ^[a-z][a-z0-9_-]{1,31}$")
    database = await db.Database.open(path)
    try:
        async with database.read() as c:
            if await db.get_admin(c) is not None:
                raise Refused("an admin account exists; use `admin password` to change it")
            if await db.get_user_by_name(c, username) is not None:
                raise Refused(f"{username!r} is another account's name; choose a new name")
        password_hash = await asyncio.to_thread(accounts.hash_password, _read_password())
        try:
            async with database.transaction() as c:
                await db.create_user(c, username, password_hash, is_admin=True)
        except sqlite3.IntegrityError:  # created by someone else meanwhile
            raise Refused("an admin account or this username exists; nothing changed") from None
    finally:
        await database.close()
    return f"admin account {username!r} created."


async def _password(path: Path) -> str:
    database = await db.Database.open(path)
    try:
        async with database.read() as c:
            admin = await db.get_admin(c)
        if admin is None:
            raise Refused("no admin account; create one with `admin create <name>`")
        password_hash = await asyncio.to_thread(accounts.hash_password, _read_password())
        async with database.transaction() as c:
            await db.set_user_password(c, admin.id, password_hash)
    finally:
        await database.close()
    return (
        f"password of admin account {admin.username!r} changed. Open sessions end when "
        "the app restarts; restart it if the old password leaked."
    )


async def _show(path: Path) -> str:
    database = await db.Database.open(path)
    try:
        async with database.read() as c:
            admin = await db.get_admin(c)
    finally:
        await database.close()
    if admin is None:
        return "no admin"
    return f"admin: {admin.username} (created {admin.created_at})"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ainegmcp admin", description="Manage the admin account (ADR-013)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="create the admin account")
    create.add_argument("name", help="admin username")
    sub.add_parser("password", help="change the admin password")
    sub.add_parser("show", help="show the admin username and creation time")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        path = _db_path()
        if args.command == "create":
            message = asyncio.run(_create(path, args.name))
        elif args.command == "password":
            message = asyncio.run(_password(path))
        else:
            message = asyncio.run(_show(path))
    except Refused as exc:
        print(f"ainegmcp admin: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except (EOFError, KeyboardInterrupt):
        print("\nainegmcp admin: cancelled; nothing changed", file=sys.stderr)
        return EXIT_REFUSED
    print(message)
    return EXIT_OK
