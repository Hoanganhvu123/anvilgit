"""AnvilGit component node `bisect.bisect_summary`."""

from __future__ import annotations

from ..base import BisectComponentBase


class BisectBisectSummaryNode(BisectComponentBase):
    """Implements the `bisect_summary` workflow node in category `bisect`."""

    node_id: str = "bisect.bisect_summary"
    display_name: str = "BisectSummary"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
