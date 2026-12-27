"""merge_queue.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueHandlersDispatch:
    """Structured dispatch record for the merge_queue handlers subsystem."""

    key: str = "merge_queue.handlers.dispatch"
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


def build_merge_queue_handlers_dispatch(**overrides: object) -> MergeQueueHandlersDispatch:
    """Build a MergeQueueHandlersDispatch instance with optional metadata overrides."""
    return MergeQueueHandlersDispatch(metadata=dict(overrides))
