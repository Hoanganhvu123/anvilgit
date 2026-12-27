"""Abstract contract for authorization service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import AuthorizationSnapshot, AuthorizationState


class AuthorizationBase(ABC):
    """Protocol base class for AnvilGit authorization (identity)."""

    name: str = "authorization"
    layer: str = "identity"

    @abstractmethod
    def current_state(self) -> AuthorizationState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> AuthorizationSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
