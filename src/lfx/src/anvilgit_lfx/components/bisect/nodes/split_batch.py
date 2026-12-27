"""AnvilGit component node `bisect.split_batch`."""

from __future__ import annotations

from ..base import BisectComponentBase


class BisectSplitBatchNode(BisectComponentBase):
    """Implements the `split_batch` workflow node in category `bisect`."""

    node_id: str = "bisect.split_batch"
    display_name: str = "SplitBatch"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
