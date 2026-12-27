"""AnvilGit component node `stacked_diffs.layer_push`."""

from __future__ import annotations

from ..base import StackedDiffsComponentBase


class StackedDiffsLayerPushNode(StackedDiffsComponentBase):
    """Implements the `layer_push` workflow node in category `stacked_diffs`."""

    node_id: str = "stacked_diffs.layer_push"
    display_name: str = "LayerPush"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
