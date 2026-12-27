"""Abstract contract for mirrors service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import MirrorsSnapshot, MirrorsState


class MirrorsBase(ABC):
    """Protocol base class for AnvilGit mirrors (sync)."""

    name: str = "mirrors"
    layer: str = "sync"

    @abstractmethod
    def current_state(self) -> MirrorsState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> MirrorsSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
