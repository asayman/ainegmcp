"""Restore a backup into a separate directory and check it (Phase 4, task 7).

Copies a backup database and its file-store snapshot into a NEW directory,
never over live data, then checks the copy:

* `PRAGMA integrity_check` is `ok`,
* schema version and row counts (rooms, messages, files by status, agents,
  members) are the same as in the backup,
* every `ready` file row has its bytes on disk with the recorded size and
  sha256 (and the `.txt` next to it when `text_cache` is set).

Only counts, ids and sizes are printed; no message text, no file content.
Standard library only, so it runs with the server's `python3`. Run as root
on the server (backups are root-only):

    sudo python3 scripts/restore_backup.py --db backup/<date>.db \\
        --files backup/files/<date> --to /tmp/ainegmcp-restore-<date>

To put the restored copy into service, see docs/infra/deployment.md.
Exit code 0 when every check passes.
"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

DB_NAME = "ainegmcp.db"
COUNTS = {
    "agents": "SELECT count(*) FROM agents",
    "rooms": "SELECT count(*) FROM rooms",
    "members": "SELECT count(*) FROM members",
    "messages": "SELECT count(*) FROM messages",
    "files_pending": "SELECT count(*) FROM files WHERE status = 'pending'",
    "files_ready": "SELECT count(*) FROM files WHERE status = 'ready'",
    "files_deleted": "SELECT count(*) FROM files WHERE status = 'deleted'",
}


def _open_ro(path: Path) -> sqlite3.Connection:
    # immutable: no lock and no -wal/-shm files next to a backup we only read.
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)


def snapshot(path: Path) -> dict[str, int]:
    """Schema version and row counts of a database, opened read-only."""
    conn = _open_ro(path)
    try:
        out = {"schema_version": conn.execute("PRAGMA user_version").fetchone()[0]}
        for key, sql in COUNTS.items():
            out[key] = conn.execute(sql).fetchone()[0]
        return out
    finally:
        conn.close()


def integrity(path: Path) -> str:
    conn = _open_ro(path)
    try:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        return "; ".join(r[0] for r in rows)
    finally:
        conn.close()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_files(db: Path, files_root: Path) -> list[str]:
    """Problems with the bytes of `ready` files: one line per file, no content."""
    problems: list[str] = []
    conn = _open_ro(db)
    try:
        rows = conn.execute(
            "SELECT id, room, size, sha256, text_cache FROM files WHERE status = 'ready'"
        ).fetchall()
    finally:
        conn.close()
    for file_id, room, size, sha, text_cache in rows:
        path = files_root / room / file_id
        if not path.is_file():
            problems.append(f"missing {room}/{file_id}")
            continue
        if size is not None and path.stat().st_size != size:
            problems.append(f"size {room}/{file_id}: {path.stat().st_size} != {size}")
        elif sha and _sha256(path) != sha:
            problems.append(f"sha256 {room}/{file_id}")
        if text_cache and not (files_root / room / text_cache).is_file():
            problems.append(f"missing text {room}/{text_cache}")
    return problems


def _refuse(target: Path, live: list[Path]) -> str | None:
    if target.exists() and any(target.iterdir()):
        return f"target {target} exists and is not empty"
    t = target.resolve()
    for p in live:
        p = p.resolve()
        if t == p or p in t.parents or t in p.parents:
            return f"target {target} overlaps {p}"
    return None


def restore(db: Path, files: Path | None, target: Path) -> Path:
    """Copy the backup into `target` (created, mode 700). Returns the new database."""
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(target, 0o700)  # backups hold message text in plain form
    out = target / DB_NAME
    src = _open_ro(db)
    dst = sqlite3.connect(out)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    # Real copies, not hard links: the restored copy must not change the backup.
    if files is not None:
        shutil.copytree(files, target / "files", symlinks=False)
    else:
        (target / "files").mkdir()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path, required=True, help="backup database (.db)")
    ap.add_argument("--files", type=Path, help="file-store snapshot directory")
    ap.add_argument("--to", type=Path, required=True, help="new, empty directory")
    ap.add_argument(
        "--live",
        type=Path,
        action="append",
        default=[],
        help="live data directory the target must not touch (repeatable)",
    )
    args = ap.parse_args(argv)

    if not args.db.is_file():
        print(f"FAIL backup database not found: {args.db}")
        return 2
    if args.files is not None and not args.files.is_dir():
        print(f"FAIL file snapshot not found: {args.files}")
        return 2
    sources = [args.db.parent, *([args.files] if args.files else []), *args.live]
    if reason := _refuse(args.to, sources):
        print(f"FAIL {reason}")
        return 2

    try:
        before = snapshot(args.db)
    except sqlite3.DatabaseError as exc:
        print(f"FAIL backup database unreadable: {exc}")
        return 1
    restored = restore(args.db, args.files, args.to)
    checks: list[tuple[str, bool, str]] = []

    result = integrity(restored)
    checks.append(("integrity_check", result == "ok", result))
    after = snapshot(restored)
    for key in before:
        checks.append((key, before[key] == after[key], f"{after[key]} (backup {before[key]})"))
    problems = check_files(restored, args.to / "files")
    checks.append(("file bytes", not problems, f"{len(problems)} problem(s)"))

    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    for p in problems:
        print(f"  {p}")
    print(json.dumps({"restored_to": str(args.to), **after}))
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
