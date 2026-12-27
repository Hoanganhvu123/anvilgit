"""analytics.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsSchemasModels:
    """Structured models record for the analytics schemas subsystem."""

    key: str = "analytics.schemas.models"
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


def build_analytics_schemas_models(**overrides: object) -> AnalyticsSchemasModels:
    """Build a AnalyticsSchemasModels instance with optional metadata overrides."""
    return AnalyticsSchemasModels(metadata=dict(overrides))
