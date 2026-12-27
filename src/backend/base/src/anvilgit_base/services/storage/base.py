"""Abstract contract for storage service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import StorageSnapshot, StorageState


class StorageBase(ABC):
    """Protocol base class for AnvilGit storage (infra)."""

    name: str = "storage"
    layer: str = "infra"

    @abstractmethod
    def current_state(self) -> StorageState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> StorageSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
