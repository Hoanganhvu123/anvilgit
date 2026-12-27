"""merge_queue.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueSchemasInputs:
    """Structured inputs record for the merge_queue schemas subsystem."""

    key: str = "merge_queue.schemas.inputs"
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


def build_merge_queue_schemas_inputs(**overrides: object) -> MergeQueueSchemasInputs:
    """Build a MergeQueueSchemasInputs instance with optional metadata overrides."""
    return MergeQueueSchemasInputs(metadata=dict(overrides))
