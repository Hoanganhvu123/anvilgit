"""Abstract contract for auth service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import AuthSnapshot, AuthState


class AuthBase(ABC):
    """Protocol base class for AnvilGit auth (identity)."""

    name: str = "auth"
    layer: str = "identity"

    @abstractmethod
    def current_state(self) -> AuthState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> AuthSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
