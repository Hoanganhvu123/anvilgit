"""AnvilGit component node `merge_queue.priority_sort`."""

from __future__ import annotations

from ..base import MergeQueueComponentBase


class MergeQueuePrioritySortNode(MergeQueueComponentBase):
    """Implements the `priority_sort` workflow node in category `merge_queue`."""

    node_id: str = "merge_queue.priority_sort"
    display_name: str = "PrioritySort"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
