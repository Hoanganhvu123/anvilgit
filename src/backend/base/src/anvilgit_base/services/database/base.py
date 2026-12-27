"""Abstract contract for database service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import DatabaseSnapshot, DatabaseState


class DatabaseBase(ABC):
    """Protocol base class for AnvilGit database (infra)."""

    name: str = "database"
    layer: str = "infra"

    @abstractmethod
    def current_state(self) -> DatabaseState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> DatabaseSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
