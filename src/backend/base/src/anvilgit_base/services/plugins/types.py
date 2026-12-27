"""Domain value types for the AnvilGit plugins service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class PluginsState(str, Enum):
    """Canonical lifecycle states for plugins operations."""

    DISCOVERED = "discovered"
    VALIDATED = "validated"
    ACTIVE = "active"
    DISABLED = "disabled"


SERVICE_CAPABILITIES: tuple[str, ...] = ("manifest_v1", "cap_sandbox", "version_pin")
SERVICE_METRICS: tuple[str, ...] = ("loaded", "rejected", "hook_calls")


@dataclass(slots=True)
class PluginsSnapshot:
    """Point-in-time operational snapshot for plugins."""

    service: str = "plugins"
    layer: str = "ext"
    state: PluginsState = PluginsState.DISCOVERED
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
