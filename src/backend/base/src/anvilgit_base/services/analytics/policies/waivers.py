"""analytics.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsPoliciesWaivers:
    """Structured waivers record for the analytics policies subsystem."""

    key: str = "analytics.policies.waivers"
    layer: str = "review"
    active: bool = True
    tags: tuple[str, ...] = ("slop_cohort", "mttr_series", "radius_dist")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_analytics_policies_waivers(**overrides: object) -> AnalyticsPoliciesWaivers:
    """Build a AnalyticsPoliciesWaivers instance with optional metadata overrides."""
    return AnalyticsPoliciesWaivers(metadata=dict(overrides))
