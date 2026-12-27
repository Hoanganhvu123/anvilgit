"""Exception classes for AnvilGit `io`."""

from __future__ import annotations


class IoError(Exception):
    """Raised when a `io` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "IO_ERROR") -> None:
        super().__init__(message)
        self.code = code
