"""analytics.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsPoliciesRules:
    """Structured rules record for the analytics policies subsystem."""

    key: str = "analytics.policies.rules"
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


def build_analytics_policies_rules(**overrides: object) -> AnalyticsPoliciesRules:
    """Build a AnalyticsPoliciesRules instance with optional metadata overrides."""
    return AnalyticsPoliciesRules(metadata=dict(overrides))
