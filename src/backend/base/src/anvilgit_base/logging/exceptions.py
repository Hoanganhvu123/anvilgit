"""Exception classes for AnvilGit `logging`."""

from __future__ import annotations


class LoggingError(Exception):
    """Raised when a `logging` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "LOGGING_ERROR") -> None:
        super().__init__(message)
        self.code = code
