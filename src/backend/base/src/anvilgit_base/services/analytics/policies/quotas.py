"""analytics.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsPoliciesQuotas:
    """Structured quotas record for the analytics policies subsystem."""

    key: str = "analytics.policies.quotas"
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


def build_analytics_policies_quotas(**overrides: object) -> AnalyticsPoliciesQuotas:
    """Build a AnalyticsPoliciesQuotas instance with optional metadata overrides."""
    return AnalyticsPoliciesQuotas(metadata=dict(overrides))
