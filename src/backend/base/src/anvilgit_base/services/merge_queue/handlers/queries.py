"""merge_queue.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueHandlersQueries:
    """Structured queries record for the merge_queue handlers subsystem."""

    key: str = "merge_queue.handlers.queries"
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


def build_merge_queue_handlers_queries(**overrides: object) -> MergeQueueHandlersQueries:
    """Build a MergeQueueHandlersQueries instance with optional metadata overrides."""
    return MergeQueueHandlersQueries(metadata=dict(overrides))
