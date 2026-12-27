"""telemetry.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetryBackendsLimits:
    """Structured limits record for the telemetry backends subsystem."""

    key: str = "telemetry.backends.limits"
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


def build_telemetry_backends_limits(**overrides: object) -> TelemetryBackendsLimits:
    """Build a TelemetryBackendsLimits instance with optional metadata overrides."""
    return TelemetryBackendsLimits(metadata=dict(overrides))
