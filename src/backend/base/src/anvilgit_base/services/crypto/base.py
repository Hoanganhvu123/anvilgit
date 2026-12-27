"""Abstract contract for crypto service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import CryptoSnapshot, CryptoState


class CryptoBase(ABC):
    """Protocol base class for AnvilGit crypto (security)."""

    name: str = "crypto"
    layer: str = "security"

    @abstractmethod
    def current_state(self) -> CryptoState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> CryptoSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
