"""analytics.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsBackendsAdapter:
    """Structured adapter record for the analytics backends subsystem."""

    key: str = "analytics.backends.adapter"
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


def build_analytics_backends_adapter(**overrides: object) -> AnalyticsBackendsAdapter:
    """Build a AnalyticsBackendsAdapter instance with optional metadata overrides."""
    return AnalyticsBackendsAdapter(metadata=dict(overrides))
