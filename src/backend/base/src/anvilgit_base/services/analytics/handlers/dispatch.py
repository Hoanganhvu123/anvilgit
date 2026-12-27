"""analytics.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsHandlersDispatch:
    """Structured dispatch record for the analytics handlers subsystem."""

    key: str = "analytics.handlers.dispatch"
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


def build_analytics_handlers_dispatch(**overrides: object) -> AnalyticsHandlersDispatch:
    """Build a AnalyticsHandlersDispatch instance with optional metadata overrides."""
    return AnalyticsHandlersDispatch(metadata=dict(overrides))
