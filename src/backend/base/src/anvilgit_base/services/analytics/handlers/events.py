"""analytics.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsHandlersEvents:
    """Structured events record for the analytics handlers subsystem."""

    key: str = "analytics.handlers.events"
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


def build_analytics_handlers_events(**overrides: object) -> AnalyticsHandlersEvents:
    """Build a AnalyticsHandlersEvents instance with optional metadata overrides."""
    return AnalyticsHandlersEvents(metadata=dict(overrides))
