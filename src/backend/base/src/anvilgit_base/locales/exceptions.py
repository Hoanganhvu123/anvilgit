"""Exception classes for AnvilGit `locales`."""

from __future__ import annotations


class LocalesError(Exception):
    """Raised when a `locales` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "LOCALES_ERROR") -> None:
        super().__init__(message)
        self.code = code
