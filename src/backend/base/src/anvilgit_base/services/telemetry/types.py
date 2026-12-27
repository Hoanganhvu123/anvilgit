"""Domain value types for the AnvilGit telemetry service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class TelemetryState(str, Enum):
    """Canonical lifecycle states for telemetry operations."""

    COLLECTING = "collecting"
    FLUSHING = "flushing"
    PAUSED = "paused"


SERVICE_CAPABILITIES: tuple[str, ...] = ("counter_vec", "histogram", "label_guard")
SERVICE_METRICS: tuple[str, ...] = ("samples_emitted", "scrapes", "dropped")


@dataclass(slots=True)
class TelemetrySnapshot:
    """Point-in-time operational snapshot for telemetry."""

    service: str = "telemetry"
    layer: str = "obs"
    state: TelemetryState = TelemetryState.COLLECTING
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
