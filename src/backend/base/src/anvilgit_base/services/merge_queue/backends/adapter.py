"""merge_queue.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueBackendsAdapter:
    """Structured adapter record for the merge_queue backends subsystem."""

    key: str = "merge_queue.backends.adapter"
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


def build_merge_queue_backends_adapter(**overrides: object) -> MergeQueueBackendsAdapter:
    """Build a MergeQueueBackendsAdapter instance with optional metadata overrides."""
    return MergeQueueBackendsAdapter(metadata=dict(overrides))
