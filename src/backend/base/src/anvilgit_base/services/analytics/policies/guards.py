"""analytics.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsPoliciesGuards:
    """Structured guards record for the analytics policies subsystem."""

    key: str = "analytics.policies.guards"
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


def build_analytics_policies_guards(**overrides: object) -> AnalyticsPoliciesGuards:
    """Build a AnalyticsPoliciesGuards instance with optional metadata overrides."""
    return AnalyticsPoliciesGuards(metadata=dict(overrides))
