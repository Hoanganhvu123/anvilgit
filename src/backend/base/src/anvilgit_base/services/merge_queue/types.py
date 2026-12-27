"""Domain value types for the AnvilGit merge_queue service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class MergeQueueState(str, Enum):
    """Canonical lifecycle states for merge_queue operations."""

    WAITING = "waiting"
    BATCHING = "batching"
    TESTING = "testing"
    MERGED = "merged"
    EJECTED = "ejected"


SERVICE_CAPABILITIES: tuple[str, ...] = ("speculative_batch", "priority_lane", "fast_forward")
SERVICE_METRICS: tuple[str, ...] = ("queue_depth", "batch_pass_rate", "ff_merges")


@dataclass(slots=True)
class MergeQueueSnapshot:
    """Point-in-time operational snapshot for merge_queue."""

    service: str = "merge_queue"
    layer: str = "merge"
    state: MergeQueueState = MergeQueueState.WAITING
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
