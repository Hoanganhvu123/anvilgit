"""AnvilGit component node `bisect.test_left`."""

from __future__ import annotations

from ..base import BisectComponentBase


class BisectTestLeftNode(BisectComponentBase):
    """Implements the `test_left` workflow node in category `bisect`."""

    node_id: str = "bisect.test_left"
    display_name: str = "TestLeft"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
