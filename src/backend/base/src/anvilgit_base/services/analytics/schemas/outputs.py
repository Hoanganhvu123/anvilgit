"""analytics.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsSchemasOutputs:
    """Structured outputs record for the analytics schemas subsystem."""

    key: str = "analytics.schemas.outputs"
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


def build_analytics_schemas_outputs(**overrides: object) -> AnalyticsSchemasOutputs:
    """Build a AnalyticsSchemasOutputs instance with optional metadata overrides."""
    return AnalyticsSchemasOutputs(metadata=dict(overrides))
