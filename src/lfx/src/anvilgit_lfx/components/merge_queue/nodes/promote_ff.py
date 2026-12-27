"""AnvilGit component node `merge_queue.promote_ff`."""

from __future__ import annotations

from ..base import MergeQueueComponentBase


class MergeQueuePromoteFfNode(MergeQueueComponentBase):
    """Implements the `promote_ff` workflow node in category `merge_queue`."""

    node_id: str = "merge_queue.promote_ff"
    display_name: str = "PromoteFf"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
