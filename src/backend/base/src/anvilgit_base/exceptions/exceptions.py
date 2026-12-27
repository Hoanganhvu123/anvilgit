"""Exception classes for AnvilGit `exceptions`."""

from __future__ import annotations


class ExceptionsError(Exception):
    """Raised when a `exceptions` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "EXCEPTIONS_ERROR") -> None:
        super().__init__(message)
        self.code = code
