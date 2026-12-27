"""Domain value types for the AnvilGit state service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class StateState(str, Enum):
    """Canonical lifecycle states for state operations."""

    FREE = "free"
    HELD = "held"
    EXPIRING = "expiring"
    RELEASED = "released"


SERVICE_CAPABILITIES: tuple[str, ...] = ("cas_version", "ttl_lease", "fencing_token")
SERVICE_METRICS: tuple[str, ...] = ("cas_ok", "cas_conflict", "leases_live")


@dataclass(slots=True)
class StateSnapshot:
    """Point-in-time operational snapshot for state."""

    service: str = "state"
    layer: str = "infra"
    state: StateState = StateState.FREE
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
