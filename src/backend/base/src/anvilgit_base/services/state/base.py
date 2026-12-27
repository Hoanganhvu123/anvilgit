"""Abstract contract for state service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import StateSnapshot, StateState


class StateBase(ABC):
    """Protocol base class for AnvilGit state (infra)."""

    name: str = "state"
    layer: str = "infra"

    @abstractmethod
    def current_state(self) -> StateState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> StateSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
