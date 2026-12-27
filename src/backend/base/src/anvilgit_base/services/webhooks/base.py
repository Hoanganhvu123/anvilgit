"""Abstract contract for webhooks service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import WebhooksSnapshot, WebhooksState


class WebhooksBase(ABC):
    """Protocol base class for AnvilGit webhooks (integration)."""

    name: str = "webhooks"
    layer: str = "integration"

    @abstractmethod
    def current_state(self) -> WebhooksState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> WebhooksSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
