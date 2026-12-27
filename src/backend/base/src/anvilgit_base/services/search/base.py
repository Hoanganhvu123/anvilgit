"""Abstract contract for search service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import SearchSnapshot, SearchState


class SearchBase(ABC):
    """Protocol base class for AnvilGit search (discovery)."""

    name: str = "search"
    layer: str = "discovery"

    @abstractmethod
    def current_state(self) -> SearchState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> SearchSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
