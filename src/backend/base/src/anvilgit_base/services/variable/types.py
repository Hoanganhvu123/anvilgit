"""Domain value types for the AnvilGit variable service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class VariableState(str, Enum):
    """Canonical lifecycle states for variable operations."""

    UNSET = "unset"
    INHERITED = "inherited"
    OVERRIDDEN = "overridden"
    FROZEN = "frozen"


SERVICE_CAPABILITIES: tuple[str, ...] = ("env_merge", "prefix_guard", "freeze_tag")
SERVICE_METRICS: tuple[str, ...] = ("vars_resolved", "masked_hits", "scope_miss")


@dataclass(slots=True)
class VariableSnapshot:
    """Point-in-time operational snapshot for variable."""

    service: str = "variable"
    layer: str = "infra"
    state: VariableState = VariableState.UNSET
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
