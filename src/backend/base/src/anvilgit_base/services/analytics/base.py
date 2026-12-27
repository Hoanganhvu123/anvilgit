"""Abstract contract for analytics service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import AnalyticsSnapshot, AnalyticsState


class AnalyticsBase(ABC):
    """Protocol base class for AnvilGit analytics (review)."""

    name: str = "analytics"
    layer: str = "review"

    @abstractmethod
    def current_state(self) -> AnalyticsState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> AnalyticsSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
