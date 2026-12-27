"""AnvilGit domain package `mirror_sync`: Bidirectional remote mirror reconciliation and drift detection."""

from .contracts import MirrorSyncContract
from .exceptions import MirrorSyncError
from .types import MirrorSyncContext, MirrorSyncRecord

SUBMODULES: tuple[str, ...] = ("discovery", "refspecs", "pull", "push", "drift", "conflicts", "schedules", "providers")

__all__ = [
    "MirrorSyncContext",
    "MirrorSyncContract",
    "MirrorSyncError",
    "MirrorSyncRecord",
    "SUBMODULES",
]
