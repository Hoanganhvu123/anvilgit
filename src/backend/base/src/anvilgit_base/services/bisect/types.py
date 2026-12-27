"""Domain value types for the AnvilGit bisect service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class BisectState(str, Enum):
    """Canonical lifecycle states for bisect operations."""

    QUEUED = "queued"
    SPLITTING = "splitting"
    TESTING_HALF = "testing_half"
    ISOLATED = "isolated"
    INCONCLUSIVE = "inconclusive"


SERVICE_CAPABILITIES: tuple[str, ...] = ("binary_split", "midpoint_pick", "culprit_eject")
SERVICE_METRICS: tuple[str, ...] = ("bisect_runs", "culprits_found", "steps_avg")


@dataclass(slots=True)
class BisectSnapshot:
    """Point-in-time operational snapshot for bisect."""

    service: str = "bisect"
    layer: str = "merge"
    state: BisectState = BisectState.QUEUED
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
