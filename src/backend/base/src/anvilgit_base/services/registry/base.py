"""Abstract contract for registry service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import RegistrySnapshot, RegistryState


class RegistryBase(ABC):
    """Protocol base class for AnvilGit registry (artifacts)."""

    name: str = "registry"
    layer: str = "artifacts"

    @abstractmethod
    def current_state(self) -> RegistryState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> RegistrySnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
