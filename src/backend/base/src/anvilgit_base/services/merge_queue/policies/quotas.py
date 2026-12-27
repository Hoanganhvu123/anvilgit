"""merge_queue.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MergeQueuePoliciesQuotas:
    """Structured quotas record for the merge_queue policies subsystem."""

    key: str = "merge_queue.policies.quotas"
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


def build_merge_queue_policies_quotas(**overrides: object) -> MergeQueuePoliciesQuotas:
    """Build a MergeQueuePoliciesQuotas instance with optional metadata overrides."""
    return MergeQueuePoliciesQuotas(metadata=dict(overrides))
