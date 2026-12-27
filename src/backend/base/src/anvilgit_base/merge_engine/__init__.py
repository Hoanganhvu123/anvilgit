"""AnvilGit domain package `merge_engine`: Speculative batch assembly, conflict detection, and stack rebase."""

from .contracts import MergeEngineContract
from .exceptions import MergeEngineError
from .types import MergeEngineContext, MergeEngineRecord

SUBMODULES: tuple[str, ...] = ("batches", "lanes", "conflicts", "rebase", "ff_apply", "priority", "locks", "rollbacks")

__all__ = [
    "MergeEngineContext",
    "MergeEngineContract",
    "MergeEngineError",
    "MergeEngineRecord",
    "SUBMODULES",
]
