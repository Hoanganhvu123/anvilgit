"""Exception classes for AnvilGit `interface`."""

from __future__ import annotations


class InterfaceError(Exception):
    """Raised when a `interface` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "INTERFACE_ERROR") -> None:
        super().__init__(message)
        self.code = code
