"""Exception classes for AnvilGit `serialization`."""

from __future__ import annotations


class SerializationError(Exception):
    """Raised when a `serialization` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "SERIALIZATION_ERROR") -> None:
        super().__init__(message)
        self.code = code
