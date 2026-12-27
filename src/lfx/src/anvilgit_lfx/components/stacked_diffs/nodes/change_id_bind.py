"""AnvilGit component node `stacked_diffs.change_id_bind`."""

from __future__ import annotations

from ..base import StackedDiffsComponentBase


class StackedDiffsChangeIdBindNode(StackedDiffsComponentBase):
    """Implements the `change_id_bind` workflow node in category `stacked_diffs`."""

    node_id: str = "stacked_diffs.change_id_bind"
    display_name: str = "ChangeIdBind"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
