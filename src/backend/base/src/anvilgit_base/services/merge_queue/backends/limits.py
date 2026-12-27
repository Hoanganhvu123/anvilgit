"""merge_queue.backends.limits: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueueBackendsLimits:
    """Structured limits record for the merge_queue backends subsystem."""

    key: str = "merge_queue.backends.limits"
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


def build_merge_queue_backends_limits(**overrides: object) -> MergeQueueBackendsLimits:
    """Build a MergeQueueBackendsLimits instance with optional metadata overrides."""
    return MergeQueueBackendsLimits(metadata=dict(overrides))
