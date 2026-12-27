"""Exception classes for AnvilGit `custom`."""

from __future__ import annotations


class CustomError(Exception):
    """Raised when a `custom` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "CUSTOM_ERROR") -> None:
        super().__init__(message)
        self.code = code
