"""analytics.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsBackendsLimits:
    """Structured limits record for the analytics backends subsystem."""

    key: str = "analytics.backends.limits"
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


def build_analytics_backends_limits(**overrides: object) -> AnalyticsBackendsLimits:
    """Build a AnalyticsBackendsLimits instance with optional metadata overrides."""
    return AnalyticsBackendsLimits(metadata=dict(overrides))
