"""AnvilGit component node `bisect.test_right`."""

from __future__ import annotations

from ..base import BisectComponentBase


class BisectTestRightNode(BisectComponentBase):
    """Implements the `test_right` workflow node in category `bisect`."""

    node_id: str = "bisect.test_right"
    display_name: str = "TestRight"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
