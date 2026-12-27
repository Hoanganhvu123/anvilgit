"""telemetry.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetryPoliciesGuards:
    """Structured guards record for the telemetry policies subsystem."""

    key: str = "telemetry.policies.guards"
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


def build_telemetry_policies_guards(**overrides: object) -> TelemetryPoliciesGuards:
    """Build a TelemetryPoliciesGuards instance with optional metadata overrides."""
    return TelemetryPoliciesGuards(metadata=dict(overrides))
