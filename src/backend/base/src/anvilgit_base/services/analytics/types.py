"""Domain value types for the AnvilGit analytics service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class AnalyticsState(str, Enum):
    """Canonical lifecycle states for analytics operations."""

    RAW = "raw"
    AGGREGATING = "aggregating"
    MATERIALIZED = "materialized"


SERVICE_CAPABILITIES: tuple[str, ...] = ("slop_cohort", "mttr_series", "radius_dist")
SERVICE_METRICS: tuple[str, ...] = ("rollups_built", "cohort_rows", "stale_slices")


@dataclass(slots=True)
class AnalyticsSnapshot:
    """Point-in-time operational snapshot for analytics."""

    service: str = "analytics"
    layer: str = "review"
    state: AnalyticsState = AnalyticsState.RAW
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
