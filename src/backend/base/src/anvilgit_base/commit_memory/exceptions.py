"""Exception classes for AnvilGit `commit_memory`."""

from __future__ import annotations


class CommitMemoryError(Exception):
    """Raised when a `commit_memory` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "COMMIT_MEMORY_ERROR") -> None:
        super().__init__(message)
        self.code = code
