"""AnvilGit domain package `bisect_engine`: Binary bisection planners for failing speculative merge batches."""

from .contracts import BisectEngineContract
from .exceptions import BisectEngineError
from .types import BisectEngineContext, BisectEngineRecord

SUBMODULES: tuple[str, ...] = ("splitters", "schedules", "verdicts", "history", "heuristics", "isolation", "replays", "metrics")

__all__ = [
    "BisectEngineContext",
    "BisectEngineContract",
    "BisectEngineError",
    "BisectEngineRecord",
    "SUBMODULES",
]
