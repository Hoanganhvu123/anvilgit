"""AnvilGit component node `merge_queue.lane_status`."""

from __future__ import annotations

from ..base import MergeQueueComponentBase


class MergeQueueLaneStatusNode(MergeQueueComponentBase):
    """Implements the `lane_status` workflow node in category `merge_queue`."""

    node_id: str = "merge_queue.lane_status"
    display_name: str = "LaneStatus"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
