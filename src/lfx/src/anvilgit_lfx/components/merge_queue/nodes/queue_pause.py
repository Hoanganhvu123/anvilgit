"""AnvilGit component node `merge_queue.queue_pause`."""

from __future__ import annotations

from ..base import MergeQueueComponentBase


class MergeQueueQueuePauseNode(MergeQueueComponentBase):
    """Implements the `queue_pause` workflow node in category `merge_queue`."""

    node_id: str = "merge_queue.queue_pause"
    display_name: str = "QueuePause"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
