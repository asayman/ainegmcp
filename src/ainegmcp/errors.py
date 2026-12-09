"""Tool errors with a code from docs/api/errors.md."""

from __future__ import annotations

from typing import Any


class ServiceError(Exception):
    """A tool error with a code from docs/api/errors.md."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.extra = extra

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.extra}
