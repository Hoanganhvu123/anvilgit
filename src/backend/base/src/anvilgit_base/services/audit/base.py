"""Abstract contract for audit service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import AuditSnapshot, AuditState


class AuditBase(ABC):
    """Protocol base class for AnvilGit audit (security)."""

    name: str = "audit"
    layer: str = "security"

    @abstractmethod
    def current_state(self) -> AuditState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> AuditSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
