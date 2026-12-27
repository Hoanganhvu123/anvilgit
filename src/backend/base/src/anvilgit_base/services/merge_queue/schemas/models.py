"""merge_queue.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueSchemasModels:
    """Structured models record for the merge_queue schemas subsystem."""

    key: str = "merge_queue.schemas.models"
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


def build_merge_queue_schemas_models(**overrides: object) -> MergeQueueSchemasModels:
    """Build a MergeQueueSchemasModels instance with optional metadata overrides."""
    return MergeQueueSchemasModels(metadata=dict(overrides))
