"""Domain value types for the AnvilGit settings service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SettingsState(str, Enum):
    """Canonical lifecycle states for settings operations."""

    DEFAULT = "default"
    OVERRIDDEN = "overridden"
    VALIDATED = "validated"
    LOCKED = "locked"


SERVICE_CAPABILITIES: tuple[str, ...] = ("schema_check", "hot_reload", "diff_view")
SERVICE_METRICS: tuple[str, ...] = ("overrides_active", "reloads", "validation_err")


@dataclass(slots=True)
class SettingsSnapshot:
    """Point-in-time operational snapshot for settings."""

    service: str = "settings"
    layer: str = "infra"
    state: SettingsState = SettingsState.DEFAULT
    active_items: int = 0
    counters: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "service": self.service,
            "layer": self.layer,
            "state": self.state.value,
            "active_items": self.active_items,
            "counters": dict(self.counters),
        }
