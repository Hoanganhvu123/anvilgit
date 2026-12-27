"""telemetry.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetryHandlersEvents:
    """Structured events record for the telemetry handlers subsystem."""

    key: str = "telemetry.handlers.events"
    layer: str = "obs"
    active: bool = True
    tags: tuple[str, ...] = ("counter_vec", "histogram", "label_guard")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_telemetry_handlers_events(**overrides: object) -> TelemetryHandlersEvents:
    """Build a TelemetryHandlersEvents instance with optional metadata overrides."""
    return TelemetryHandlersEvents(metadata=dict(overrides))
