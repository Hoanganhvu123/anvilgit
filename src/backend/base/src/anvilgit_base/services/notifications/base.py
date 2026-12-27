"""Abstract contract for notifications service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import NotificationsSnapshot, NotificationsState


class NotificationsBase(ABC):
    """Protocol base class for AnvilGit notifications (integration)."""

    name: str = "notifications"
    layer: str = "integration"

    @abstractmethod
    def current_state(self) -> NotificationsState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> NotificationsSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
