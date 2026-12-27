"""trails.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailsSchemasModels:
    """Structured models record for the trails schemas subsystem."""

    key: str = "trails.schemas.models"
    layer: str = "review"
    active: bool = True
    tags: tuple[str, ...] = ("ast_slop", "tamper_diff", "radius_budget")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_trails_schemas_models(**overrides: object) -> TrailsSchemasModels:
    """Build a TrailsSchemasModels instance with optional metadata overrides."""
    return TrailsSchemasModels(metadata=dict(overrides))
