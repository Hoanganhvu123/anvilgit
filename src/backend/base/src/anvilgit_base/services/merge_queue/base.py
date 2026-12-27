"""Abstract contract for merge_queue service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import MergeQueueSnapshot, MergeQueueState


class MergeQueueBase(ABC):
    """Protocol base class for AnvilGit merge_queue (merge)."""

    name: str = "merge_queue"
    layer: str = "merge"

    @abstractmethod
    def current_state(self) -> MergeQueueState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> MergeQueueSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
