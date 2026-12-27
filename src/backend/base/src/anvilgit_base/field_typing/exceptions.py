"""Exception classes for AnvilGit `field_typing`."""

from __future__ import annotations


class FieldTypingError(Exception):
    """Raised when a `field_typing` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "FIELD_TYPING_ERROR") -> None:
        super().__init__(message)
        self.code = code
