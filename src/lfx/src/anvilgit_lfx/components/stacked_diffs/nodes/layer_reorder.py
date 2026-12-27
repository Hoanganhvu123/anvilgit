"""AnvilGit component node `stacked_diffs.layer_reorder`."""

from __future__ import annotations

from ..base import StackedDiffsComponentBase


class StackedDiffsLayerReorderNode(StackedDiffsComponentBase):
    """Implements the `layer_reorder` workflow node in category `stacked_diffs`."""

    node_id: str = "stacked_diffs.layer_reorder"
    display_name: str = "LayerReorder"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
