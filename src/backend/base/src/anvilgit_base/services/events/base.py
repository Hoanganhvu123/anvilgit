"""Abstract contract for events service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import EventsSnapshot, EventsState


class EventsBase(ABC):
    """Protocol base class for AnvilGit events (async)."""

    name: str = "events"
    layer: str = "async"

    @abstractmethod
    def current_state(self) -> EventsState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> EventsSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
