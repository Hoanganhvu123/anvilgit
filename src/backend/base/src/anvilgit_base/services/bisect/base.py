"""Abstract contract for bisect service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import BisectSnapshot, BisectState


class BisectBase(ABC):
    """Protocol base class for AnvilGit bisect (merge)."""

    name: str = "bisect"
    layer: str = "merge"

    @abstractmethod
    def current_state(self) -> BisectState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> BisectSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
