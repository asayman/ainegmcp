"""Room folders on disk and the file name rule (docs/architecture/file-sharing.md).

A file is stored as `<files_dir>/<room>/<file_id>`. The name an agent gives is
kept only in the database, so it never reaches a path on disk.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

import magic
from pypdf import PdfReader

from ainegmcp.errors import ServiceError

__all__ = [
    "MAX_FILENAME_CHARS",
    "FileStore",
    "check_filename",
    "detect_mime",
    "detect_mime_file",
    "pdf_text",
    "is_text_mime",
    "sha256_hex",
]

log = logging.getLogger(__name__)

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


def detect_mime_file(path: Path) -> str:
    return str(magic.from_file(str(path), mime=True))


def pdf_text(path: Path) -> str | None:
    """Text of a PDF, pages marked `--- page N ---`. None if it cannot be read.

    Encrypted, broken or image-only PDFs give None (or empty pages); the agent
    then downloads the file and reads it with its own tools.
    """
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            return None
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except Exception:  # pypdf raises many kinds of errors on bad input
        log.warning("PDF text extraction failed: %s", path.name, exc_info=True)
        return None
    if not any(pages):
        return None
    return "\n".join(f"--- page {i} ---\n{text}\n" for i, text in enumerate(pages, start=1))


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

    def text_path(self, room: str, file_id: str) -> Path:
        """Extracted text of a file (PDF), next to it: `<file_id>.txt`."""
        return self.path(room, file_id).with_name(f"{file_id}.txt")

    def write_text(self, room: str, file_id: str, text: str) -> str:
        """Store extracted text atomically. Returns the name for `files.text_cache`."""
        return self._write_atomic(self.text_path(room, file_id), text.encode("utf-8")).name

    def read_text(self, room: str, file_id: str) -> str:
        return self.text_path(room, file_id).read_text("utf-8")

    def write(self, room: str, file_id: str, data: bytes) -> Path:
        """Write atomically: a reader sees the whole file or nothing."""
        return self._write_atomic(self.path(room, file_id), data)

    @staticmethod
    def _write_atomic(target: Path, data: bytes) -> Path:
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

    def new_temp(self, room: str) -> Path:
        """An empty temporary file in the room folder, for a streamed upload."""
        folder = self.path(room, "0" * 26).parent
        folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".upload-")
        os.close(fd)
        return Path(tmp)

    def commit(self, tmp: Path, room: str, file_id: str) -> Path:
        """Move a finished temporary file to its place (atomic rename)."""
        target = self.path(room, file_id)
        os.replace(tmp, target)
        return target

    def read(self, room: str, file_id: str) -> bytes:
        return self.path(room, file_id).read_bytes()

    def exists(self, room: str, file_id: str) -> bool:
        return self.path(room, file_id).is_file()

    def delete_room(self, room: str) -> bool:
        """Remove the room folder with everything in it. False if it was not there."""
        folder = self.path(room, "0" * 26).parent
        if not folder.is_dir():
            return False
        shutil.rmtree(folder)
        return True

    def delete(self, room: str, file_id: str) -> bool:
        """Remove the bytes and any extracted text. False if the bytes were not there."""
        self.text_path(room, file_id).unlink(missing_ok=True)
        try:
            self.path(room, file_id).unlink()
        except FileNotFoundError:
            return False
        return True
