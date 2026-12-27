"""Exception classes for AnvilGit `load`."""

from __future__ import annotations


class LoadError(Exception):
    """Raised when a `load` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "LOAD_ERROR") -> None:
        super().__init__(message)
        self.code = code
