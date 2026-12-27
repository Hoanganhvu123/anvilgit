"""Domain value types for the AnvilGit trails service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class TrailsState(str, Enum):
    """Canonical lifecycle states for trails operations."""

    DRAFT = "draft"
    EVALUATING = "evaluating"
    APPROVED = "approved"
    BLOCKED = "blocked"
    MERGED = "merged"


SERVICE_CAPABILITIES: tuple[str, ...] = ("ast_slop", "tamper_diff", "radius_budget")
SERVICE_METRICS: tuple[str, ...] = ("trails_open", "tamper_blocks", "rubric_avg")


@dataclass(slots=True)
class TrailsSnapshot:
    """Point-in-time operational snapshot for trails."""

    service: str = "trails"
    layer: str = "review"
    state: TrailsState = TrailsState.DRAFT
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
