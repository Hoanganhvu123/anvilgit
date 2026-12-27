"""Exception classes for AnvilGit `processing`."""

from __future__ import annotations


class ProcessingError(Exception):
    """Raised when a `processing` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "PROCESSING_ERROR") -> None:
        super().__init__(message)
        self.code = code
