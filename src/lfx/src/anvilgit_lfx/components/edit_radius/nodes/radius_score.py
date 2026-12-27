"""AnvilGit component node `edit_radius.radius_score`."""

from __future__ import annotations

from ..base import EditRadiusComponentBase


class EditRadiusRadiusScoreNode(EditRadiusComponentBase):
    """Implements the `radius_score` workflow node in category `edit_radius`."""

    node_id: str = "edit_radius.radius_score"
    display_name: str = "RadiusScore"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
