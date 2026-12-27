"""merge_queue.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueHandlersEvents:
    """Structured events record for the merge_queue handlers subsystem."""

    key: str = "merge_queue.handlers.events"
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


def build_merge_queue_handlers_events(**overrides: object) -> MergeQueueHandlersEvents:
    """Build a MergeQueueHandlersEvents instance with optional metadata overrides."""
    return MergeQueueHandlersEvents(metadata=dict(overrides))
