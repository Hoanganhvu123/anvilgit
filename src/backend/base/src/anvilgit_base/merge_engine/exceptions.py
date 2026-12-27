"""Exception classes for AnvilGit `merge_engine`."""

from __future__ import annotations


class MergeEngineError(Exception):
    """Raised when a `merge_engine` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "MERGE_ENGINE_ERROR") -> None:
        super().__init__(message)
        self.code = code
