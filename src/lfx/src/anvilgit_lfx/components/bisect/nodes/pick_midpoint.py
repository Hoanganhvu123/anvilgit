"""AnvilGit component node `bisect.pick_midpoint`."""

from __future__ import annotations

from ..base import BisectComponentBase


class BisectPickMidpointNode(BisectComponentBase):
    """Implements the `pick_midpoint` workflow node in category `bisect`."""

    node_id: str = "bisect.pick_midpoint"
    display_name: str = "PickMidpoint"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
