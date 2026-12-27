"""AnvilGit component node `edit_radius.line_churn`."""

from __future__ import annotations

from ..base import EditRadiusComponentBase


class EditRadiusLineChurnNode(EditRadiusComponentBase):
    """Implements the `line_churn` workflow node in category `edit_radius`."""

    node_id: str = "edit_radius.line_churn"
    display_name: str = "LineChurn"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
