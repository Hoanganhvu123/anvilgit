"""mirrors.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsSchemasOutputs:
    """Structured outputs record for the mirrors schemas subsystem."""

    key: str = "mirrors.schemas.outputs"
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


def build_mirrors_schemas_outputs(**overrides: object) -> MirrorsSchemasOutputs:
    """Build a MirrorsSchemasOutputs instance with optional metadata overrides."""
    return MirrorsSchemasOutputs(metadata=dict(overrides))
