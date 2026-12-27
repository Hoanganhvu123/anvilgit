"""telemetry.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetryBackendsAdapter:
    """Structured adapter record for the telemetry backends subsystem."""

    key: str = "telemetry.backends.adapter"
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


def build_telemetry_backends_adapter(**overrides: object) -> TelemetryBackendsAdapter:
    """Build a TelemetryBackendsAdapter instance with optional metadata overrides."""
    return TelemetryBackendsAdapter(metadata=dict(overrides))
