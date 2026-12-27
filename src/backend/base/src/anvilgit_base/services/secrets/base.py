"""Abstract contract for secrets service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import SecretsSnapshot, SecretsState


class SecretsBase(ABC):
    """Protocol base class for AnvilGit secrets (security)."""

    name: str = "secrets"
    layer: str = "security"

    @abstractmethod
    def current_state(self) -> SecretsState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> SecretsSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
