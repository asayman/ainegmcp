"""Room folders on disk and the file name rule (docs/architecture/file-sharing.md).

A file is stored as `<files_dir>/<room>/<file_id>`. The name an agent gives is
kept only in the database, so it never reaches a path on disk.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

import magic

from ainegmcp.errors import ServiceError

__all__ = [
    "MAX_FILENAME_CHARS",
    "FileStore",
    "check_filename",
    "detect_mime",
    "is_text_mime",
    "sha256_hex",
]

MAX_FILENAME_CHARS = 128
_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_FILE_ID_RE = re.compile(r"^[0-9A-Z]{26}$")  # ULID
_ROOM_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


def check_filename(name: str) -> str:
    """Return `name` if it follows the rule, else raise `INVALID_FILENAME`.

    Rule: only `[A-Za-z0-9._-]`, at most 128 characters, no `..`.
    """
    if (
        not name
        or len(name) > MAX_FILENAME_CHARS
        or not _FILENAME_RE.match(name)
        or ".." in name
        or name == "."
    ):
        raise ServiceError(
            "INVALID_FILENAME",
            f"File names use only A-Z a-z 0-9 . _ -, at most {MAX_FILENAME_CHARS} "
            "characters, and no '..'.",
        )
    return name


# Types read_file returns as text, besides text/*.
_TEXT_APPLICATION = {
    "application/json",
    "application/ld+json",
    "application/x-ndjson",
    "application/xml",
    "application/javascript",
    "application/x-javascript",
    "application/x-sh",
    "application/x-shellscript",
    "application/x-yaml",
    "application/yaml",
    "application/toml",
    "application/sql",
    "application/csv",
    "application/x-empty",
}


def detect_mime(data: bytes) -> str:
    """MIME type from the content (libmagic), never from the name."""
    return str(magic.from_buffer(data, mime=True))


def is_text_mime(mime: str) -> bool:
    base = mime.split(";", 1)[0].strip().lower()
    return base.startswith("text/") or base in _TEXT_APPLICATION


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FileStore:
    """File bytes on disk, one folder per room."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def path(self, room: str, file_id: str) -> Path:
        # Room names and ULIDs are checked again here: a bad value must never
        # build a path outside the root, even if a caller skipped validation.
        if not _ROOM_RE.match(room) or not _FILE_ID_RE.match(file_id):
            raise ValueError(f"bad room or file id: {room!r}, {file_id!r}")
        return self.root / room / file_id

    def write(self, room: str, file_id: str, data: bytes) -> Path:
        """Write atomically: a reader sees the whole file or nothing."""
        target = self.path(room, file_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".upload-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return target

    def read(self, room: str, file_id: str) -> bytes:
        return self.path(room, file_id).read_bytes()

    def exists(self, room: str, file_id: str) -> bool:
        return self.path(room, file_id).is_file()

    def delete(self, room: str, file_id: str) -> bool:
        """Remove the bytes. Returns False if they were not there."""
        try:
            self.path(room, file_id).unlink()
        except FileNotFoundError:
            return False
        return True
