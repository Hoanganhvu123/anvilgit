"""Abstract contract for trails service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import TrailsSnapshot, TrailsState


class TrailsBase(ABC):
    """Protocol base class for AnvilGit trails (review)."""

    name: str = "trails"
    layer: str = "review"

    @abstractmethod
    def current_state(self) -> TrailsState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> TrailsSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
