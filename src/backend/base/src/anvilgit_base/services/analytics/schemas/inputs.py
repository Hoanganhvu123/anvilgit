"""analytics.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AnalyticsSchemasInputs:
    """Structured inputs record for the analytics schemas subsystem."""

    key: str = "analytics.schemas.inputs"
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


def build_analytics_schemas_inputs(**overrides: object) -> AnalyticsSchemasInputs:
    """Build a AnalyticsSchemasInputs instance with optional metadata overrides."""
    return AnalyticsSchemasInputs(metadata=dict(overrides))
