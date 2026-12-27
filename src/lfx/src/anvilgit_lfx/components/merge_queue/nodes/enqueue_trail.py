"""AnvilGit component node `merge_queue.enqueue_trail`."""

from __future__ import annotations

from ..base import MergeQueueComponentBase


class MergeQueueEnqueueTrailNode(MergeQueueComponentBase):
    """Implements the `enqueue_trail` workflow node in category `merge_queue`."""

    node_id: str = "merge_queue.enqueue_trail"
    display_name: str = "EnqueueTrail"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
