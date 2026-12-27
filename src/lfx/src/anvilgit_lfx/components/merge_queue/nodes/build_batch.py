"""AnvilGit component node `merge_queue.build_batch`."""

from __future__ import annotations

from ..base import MergeQueueComponentBase


class MergeQueueBuildBatchNode(MergeQueueComponentBase):
    """Implements the `build_batch` workflow node in category `merge_queue`."""

    node_id: str = "merge_queue.build_batch"
    display_name: str = "BuildBatch"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
