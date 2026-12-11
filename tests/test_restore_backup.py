"""Phase 4, task 7: restore a backup into a separate directory and check it."""

import shutil
import sqlite3
from pathlib import Path

import pytest
from script_helpers import load_script

from ainegmcp.db import Database
from ainegmcp.files import FileStore
from ainegmcp.hub import Hub
from ainegmcp.service import Limits, Service

rb = load_script("restore_backup")


@pytest.fixture
async def backup(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Live data with messages and files, then a backup made like the cron job."""
    live = tmp_path / "data"
    live.mkdir()
    d = await Database.open(live / "ainegmcp.db")
    s = Service(d, Hub(), Limits(rate_per_min=100), files=FileStore(live / "files"))
    await s.start()
    await s.join("s-a", "alpha")
    await s.join("s-b", "beta")
    await s.create_room("s-a", "konu", members=["beta"], topic="design")
    await s.send_message("s-a", room="konu", text="merhaba", to="beta")
    await s.upload_text_file("s-a", "konu", "notes.md", "# Notlar\n")
    await s.upload_text_file("s-b", "konu", "notes.md", "# Notlar v2\n")
    # sqlite3 ".backup" while the app runs, then a copy of the file store.
    bdir = tmp_path / "backup"
    bdir.mkdir()
    src = sqlite3.connect(live / "ainegmcp.db")
    dst = sqlite3.connect(bdir / "2026-12-12.db")
    src.backup(dst)
    dst.close()
    src.close()
    shutil.copytree(live / "files", bdir / "files" / "2026-12-12")
    await d.close()
    return live, bdir / "2026-12-12.db", bdir / "files" / "2026-12-12"


def _run(*args: object) -> int:
    return rb.main([str(a) for a in args])


def test_restore_passes_and_counts_match(
    backup: tuple[Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    live, db, files = backup
    target = tmp_path / "restore"
    assert _run("--db", db, "--files", files, "--to", target, "--live", live) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out
    assert "PASS integrity_check: ok" in out
    assert "PASS files_ready: 2 (backup 2)" in out
    assert (target / "ainegmcp.db").is_file()
    assert (target.stat().st_mode & 0o777) == 0o700
    assert rb.snapshot(target / "ainegmcp.db") == rb.snapshot(db)
    assert "merhaba" not in out and "Notlar" not in out  # no message text, no content
    # the backup itself is unchanged and gets no -wal/-shm files
    assert sorted(p.name for p in db.parent.iterdir()) == ["2026-12-12.db", "files"]


def test_restored_files_are_copies(backup: tuple[Path, Path, Path], tmp_path: Path) -> None:
    _, db, files = backup
    target = tmp_path / "restore"
    assert _run("--db", db, "--files", files, "--to", target) == 0
    original = next(p for p in files.rglob("*") if p.is_file())
    copy = target / "files" / original.relative_to(files)
    assert copy.stat().st_ino != original.stat().st_ino  # not a hard link


def test_missing_or_changed_bytes_fail(
    backup: tuple[Path, Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, db, files = backup
    first, second = sorted(p for p in files.rglob("*") if p.is_file())
    first.unlink()
    second.write_bytes(b"x" * second.stat().st_size)  # same size, other content
    assert _run("--db", db, "--files", files, "--to", tmp_path / "r") == 1
    out = capsys.readouterr().out
    assert "FAIL file bytes: 2 problem(s)" in out
    assert f"missing konu/{first.name}" in out
    assert f"sha256 konu/{second.name}" in out


def test_without_file_snapshot_ready_files_are_missing(
    backup: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    _, db, _ = backup
    assert _run("--db", db, "--to", tmp_path / "r") == 1


def test_unreadable_backup_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "backup").mkdir()
    bad = tmp_path / "backup" / "bad.db"
    bad.write_bytes(b"not a database" * 100)
    assert _run("--db", bad, "--to", tmp_path / "r") == 1
    assert capsys.readouterr().out.startswith("FAIL backup database unreadable:")
    assert not (tmp_path / "r").exists()


@pytest.mark.parametrize("where", ["live", "inside-live", "backup", "not-empty"])
def test_refuses_unsafe_target(
    backup: tuple[Path, Path, Path], where: str, capsys: pytest.CaptureFixture[str]
) -> None:
    live, db, files = backup
    target = {
        "live": live,
        "inside-live": live / "restore",
        "backup": db.parent / "restore",
        "not-empty": files,
    }[where]
    before = sorted(p.name for p in live.iterdir())
    assert _run("--db", db, "--files", files, "--to", target, "--live", live) == 2
    assert capsys.readouterr().out.startswith("FAIL ")
    assert sorted(p.name for p in live.iterdir()) == before
    assert not (live / "restore").exists() and not (db.parent / "restore").exists()


async def test_app_serves_the_restored_copy(
    backup: tuple[Path, Path, Path], tmp_path: Path
) -> None:
    _, db, files = backup
    target = tmp_path / "restore"
    assert _run("--db", db, "--files", files, "--to", target) == 0
    d = await Database.open(target / "ainegmcp.db")
    s = Service(d, Hub(), Limits(rate_per_min=100), files=FileStore(target / "files"))
    await s.start()
    try:
        assert await s.health() == []
        await s.join("s-a", "alpha")
        listed = await s.list_files("s-a", "konu")
        assert [(f["name"], f["version"]) for f in listed] == [("notes.md", 2)]
        page = await s.read_file("s-a", "konu", "notes.md")
        assert "Notlar v2" in page["content"]
    finally:
        await d.close()
