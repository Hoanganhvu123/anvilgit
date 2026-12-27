"""Exception classes for AnvilGit `bisect_engine`."""

from __future__ import annotations


class BisectEngineError(Exception):
    """Raised when a `bisect_engine` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "BISECT_ENGINE_ERROR") -> None:
        super().__init__(message)
        self.code = code
