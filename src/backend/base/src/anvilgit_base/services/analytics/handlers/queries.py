"""analytics.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsHandlersQueries:
    """Structured queries record for the analytics handlers subsystem."""

    key: str = "analytics.handlers.queries"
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


def build_analytics_handlers_queries(**overrides: object) -> AnalyticsHandlersQueries:
    """Build a AnalyticsHandlersQueries instance with optional metadata overrides."""
    return AnalyticsHandlersQueries(metadata=dict(overrides))
