"""Abstract contract for variable service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import VariableSnapshot, VariableState


class VariableBase(ABC):
    """Protocol base class for AnvilGit variable (infra)."""

    name: str = "variable"
    layer: str = "infra"

    @abstractmethod
    def current_state(self) -> VariableState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> VariableSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
