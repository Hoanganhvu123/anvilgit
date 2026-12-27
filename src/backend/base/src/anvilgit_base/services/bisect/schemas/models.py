"""bisect.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class BisectSchemasModels:
    """Structured models record for the bisect schemas subsystem."""

    key: str = "bisect.schemas.models"
    layer: str = "merge"
    active: bool = True
    tags: tuple[str, ...] = ("binary_split", "midpoint_pick", "culprit_eject")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_bisect_schemas_models(**overrides: object) -> BisectSchemasModels:
    """Build a BisectSchemasModels instance with optional metadata overrides."""
    return BisectSchemasModels(metadata=dict(overrides))
