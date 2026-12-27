"""AnvilGit component node `merge_queue.eject_item`."""

from __future__ import annotations

from ..base import MergeQueueComponentBase


class MergeQueueEjectItemNode(MergeQueueComponentBase):
    """Implements the `eject_item` workflow node in category `merge_queue`."""

    node_id: str = "merge_queue.eject_item"
    display_name: str = "EjectItem"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
