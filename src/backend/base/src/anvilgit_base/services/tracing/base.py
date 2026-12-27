"""Abstract contract for tracing service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import TracingSnapshot, TracingState


class TracingBase(ABC):
    """Protocol base class for AnvilGit tracing (obs)."""

    name: str = "tracing"
    layer: str = "obs"

    @abstractmethod
    def current_state(self) -> TracingState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> TracingSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
