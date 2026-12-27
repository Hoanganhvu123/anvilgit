"""telemetry.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetryHandlersDispatch:
    """Structured dispatch record for the telemetry handlers subsystem."""

    key: str = "telemetry.handlers.dispatch"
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


def build_telemetry_handlers_dispatch(**overrides: object) -> TelemetryHandlersDispatch:
    """Build a TelemetryHandlersDispatch instance with optional metadata overrides."""
    return TelemetryHandlersDispatch(metadata=dict(overrides))
