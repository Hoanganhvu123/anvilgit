"""merge_queue.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueSchemasOutputs:
    """Structured outputs record for the merge_queue schemas subsystem."""

    key: str = "merge_queue.schemas.outputs"
    layer: str = "merge"
    active: bool = True
    tags: tuple[str, ...] = ("speculative_batch", "priority_lane", "fast_forward")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_merge_queue_schemas_outputs(**overrides: object) -> MergeQueueSchemasOutputs:
    """Build a MergeQueueSchemasOutputs instance with optional metadata overrides."""
    return MergeQueueSchemasOutputs(metadata=dict(overrides))
