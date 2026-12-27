"""analytics.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsBackendsRegistry:
    """Structured registry record for the analytics backends subsystem."""

    key: str = "analytics.backends.registry"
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


def build_analytics_backends_registry(**overrides: object) -> AnalyticsBackendsRegistry:
    """Build a AnalyticsBackendsRegistry instance with optional metadata overrides."""
    return AnalyticsBackendsRegistry(metadata=dict(overrides))
