"""trails.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class TrailsSchemasOutputs:
    """Structured outputs record for the trails schemas subsystem."""

    key: str = "trails.schemas.outputs"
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


def build_trails_schemas_outputs(**overrides: object) -> TrailsSchemasOutputs:
    """Build a TrailsSchemasOutputs instance with optional metadata overrides."""
    return TrailsSchemasOutputs(metadata=dict(overrides))
