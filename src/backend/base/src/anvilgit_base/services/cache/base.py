"""Abstract contract for cache service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import CacheSnapshot, CacheState


class CacheBase(ABC):
    """Protocol base class for AnvilGit cache (infra)."""

    name: str = "cache"
    layer: str = "infra"

    @abstractmethod
    def current_state(self) -> CacheState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> CacheSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
