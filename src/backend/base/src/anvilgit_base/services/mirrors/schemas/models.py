"""mirrors.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsSchemasModels:
    """Structured models record for the mirrors schemas subsystem."""

    key: str = "mirrors.schemas.models"
    layer: str = "sync"
    active: bool = True
    tags: tuple[str, ...] = ("pull_mirror", "push_mirror", "ref_filter")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_mirrors_schemas_models(**overrides: object) -> MirrorsSchemasModels:
    """Build a MirrorsSchemasModels instance with optional metadata overrides."""
    return MirrorsSchemasModels(metadata=dict(overrides))
