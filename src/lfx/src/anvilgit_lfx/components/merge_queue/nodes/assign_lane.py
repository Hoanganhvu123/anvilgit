"""AnvilGit component node `merge_queue.assign_lane`."""

from __future__ import annotations

from ..base import MergeQueueComponentBase


class MergeQueueAssignLaneNode(MergeQueueComponentBase):
    """Implements the `assign_lane` workflow node in category `merge_queue`."""

    node_id: str = "merge_queue.assign_lane"
    display_name: str = "AssignLane"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
