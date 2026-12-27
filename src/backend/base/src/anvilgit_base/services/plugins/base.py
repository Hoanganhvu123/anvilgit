"""Abstract contract for plugins service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import PluginsSnapshot, PluginsState


class PluginsBase(ABC):
    """Protocol base class for AnvilGit plugins (ext)."""

    name: str = "plugins"
    layer: str = "ext"

    @abstractmethod
    def current_state(self) -> PluginsState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> PluginsSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
