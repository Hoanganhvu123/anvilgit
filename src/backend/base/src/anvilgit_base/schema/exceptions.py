"""Exception classes for AnvilGit `schema`."""

from __future__ import annotations


class SchemaError(Exception):
    """Raised when a `schema` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "SCHEMA_ERROR") -> None:
        super().__init__(message)
        self.code = code
