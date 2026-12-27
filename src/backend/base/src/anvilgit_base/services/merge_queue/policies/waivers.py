"""merge_queue.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueuePoliciesWaivers:
    """Structured waivers record for the merge_queue policies subsystem."""

    key: str = "merge_queue.policies.waivers"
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


def build_merge_queue_policies_waivers(**overrides: object) -> MergeQueuePoliciesWaivers:
    """Build a MergeQueuePoliciesWaivers instance with optional metadata overrides."""
    return MergeQueuePoliciesWaivers(metadata=dict(overrides))
