"""Abstract contract for memory_graph service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import MemoryGraphSnapshot, MemoryGraphState


class MemoryGraphBase(ABC):
    """Protocol base class for AnvilGit memory_graph (agent)."""

    name: str = "memory_graph"
    layer: str = "agent"

    @abstractmethod
    def current_state(self) -> MemoryGraphState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> MemoryGraphSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
