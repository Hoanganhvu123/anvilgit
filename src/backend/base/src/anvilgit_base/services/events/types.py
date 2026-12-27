"""Domain value types for the AnvilGit events service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class EventsState(str, Enum):
    """Canonical lifecycle states for events operations."""

    EMITTED = "emitted"
    DISPATCHED = "dispatched"
    ACKED = "acked"
    FAILED = "failed"


SERVICE_CAPABILITIES: tuple[str, ...] = ("topic_glob", "ordered_key", "replay_log")
SERVICE_METRICS: tuple[str, ...] = ("published", "consumed", "lag_events")


@dataclass(slots=True)
class EventsSnapshot:
    """Point-in-time operational snapshot for events."""

    service: str = "events"
    layer: str = "async"
    state: EventsState = EventsState.EMITTED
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
