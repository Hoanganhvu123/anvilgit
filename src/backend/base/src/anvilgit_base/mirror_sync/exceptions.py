"""Exception classes for AnvilGit `mirror_sync`."""

from __future__ import annotations


class MirrorSyncError(Exception):
    """Raised when a `mirror_sync` operation violates domain invariants."""

    def __init__(self, message: str, *, code: str = "MIRROR_SYNC_ERROR") -> None:
        super().__init__(message)
        self.code = code
