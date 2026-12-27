"""Domain value types for the AnvilGit policy service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class PolicyState(str, Enum):
    """Canonical lifecycle states for policy operations."""

    DRAFT = "draft"
    ENFORCED = "enforced"
    WAIVED = "waived"
    EXPIRED = "expired"


SERVICE_CAPABILITIES: tuple[str, ...] = ("max_depth_5", "waiver_ttl", "protected_ref")
SERVICE_METRICS: tuple[str, ...] = ("evals_run", "blocks", "waivers_used")


@dataclass(slots=True)
class PolicySnapshot:
    """Point-in-time operational snapshot for policy."""

    service: str = "policy"
    layer: str = "security"
    state: PolicyState = PolicyState.DRAFT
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
