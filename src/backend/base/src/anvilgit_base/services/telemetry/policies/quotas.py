"""telemetry.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TelemetryPoliciesQuotas:
    """Structured quotas record for the telemetry policies subsystem."""

    key: str = "telemetry.policies.quotas"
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


def build_telemetry_policies_quotas(**overrides: object) -> TelemetryPoliciesQuotas:
    """Build a TelemetryPoliciesQuotas instance with optional metadata overrides."""
    return TelemetryPoliciesQuotas(metadata=dict(overrides))
