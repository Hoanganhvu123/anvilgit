"""Domain value types for the AnvilGit tracing service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class TracingState(str, Enum):
    """Canonical lifecycle states for tracing operations."""

    RECORDING = "recording"
    SAMPLED = "sampled"
    EXPORTED = "exported"
    DROPPED = "dropped"


SERVICE_CAPABILITIES: tuple[str, ...] = ("w3c_traceparent", "span_links", "batch_export")
SERVICE_METRICS: tuple[str, ...] = ("spans_started", "spans_exported", "trace_errors")


@dataclass(slots=True)
class TracingSnapshot:
    """Point-in-time operational snapshot for tracing."""

    service: str = "tracing"
    layer: str = "obs"
    state: TracingState = TracingState.RECORDING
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
