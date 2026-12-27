"""mirrors.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MirrorsSchemasInputs:
    """Structured inputs record for the mirrors schemas subsystem."""

    key: str = "mirrors.schemas.inputs"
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


def build_mirrors_schemas_inputs(**overrides: object) -> MirrorsSchemasInputs:
    """Build a MirrorsSchemasInputs instance with optional metadata overrides."""
    return MirrorsSchemasInputs(metadata=dict(overrides))
