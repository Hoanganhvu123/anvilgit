"""Abstract contract for policy service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import PolicySnapshot, PolicyState


class PolicyBase(ABC):
    """Protocol base class for AnvilGit policy (security)."""

    name: str = "policy"
    layer: str = "security"

    @abstractmethod
    def current_state(self) -> PolicyState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> PolicySnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
