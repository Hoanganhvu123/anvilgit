"""AnvilGit component node `stacked_diffs.depth_guard`."""

from __future__ import annotations

from ..base import StackedDiffsComponentBase


class StackedDiffsDepthGuardNode(StackedDiffsComponentBase):
    """Implements the `depth_guard` workflow node in category `stacked_diffs`."""

    node_id: str = "stacked_diffs.depth_guard"
    display_name: str = "DepthGuard"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
