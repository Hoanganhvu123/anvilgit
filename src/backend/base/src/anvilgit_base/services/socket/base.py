"""Abstract contract for socket service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import SocketSnapshot, SocketState


class SocketBase(ABC):
    """Protocol base class for AnvilGit socket (realtime)."""

    name: str = "socket"
    layer: str = "realtime"

    @abstractmethod
    def current_state(self) -> SocketState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> SocketSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
