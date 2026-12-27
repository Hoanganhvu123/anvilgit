"""AnvilGit component node `bisect.reset_bisect`."""

from __future__ import annotations

from ..base import BisectComponentBase


class BisectResetBisectNode(BisectComponentBase):
    """Implements the `reset_bisect` workflow node in category `bisect`."""

    node_id: str = "bisect.reset_bisect"
    display_name: str = "ResetBisect"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
