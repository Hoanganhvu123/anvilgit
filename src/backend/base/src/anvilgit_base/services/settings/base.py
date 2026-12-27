"""Abstract contract for settings service implementations."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import SettingsSnapshot, SettingsState


class SettingsBase(ABC):
    """Protocol base class for AnvilGit settings (infra)."""

    name: str = "settings"
    layer: str = "infra"

    @abstractmethod
    def current_state(self) -> SettingsState:
        """Return the active lifecycle state."""

    @abstractmethod
    def snapshot(self) -> SettingsSnapshot:
        """Return an immutable operational snapshot."""

    @abstractmethod
    def record_metric(self, metric_name: str, delta: int = 1) -> int:
        """Increment a named metric counter and return the updated total."""
