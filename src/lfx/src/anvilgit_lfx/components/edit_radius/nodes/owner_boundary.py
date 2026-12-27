"""AnvilGit component node `edit_radius.owner_boundary`."""

from __future__ import annotations

from ..base import EditRadiusComponentBase


class EditRadiusOwnerBoundaryNode(EditRadiusComponentBase):
    """Implements the `owner_boundary` workflow node in category `edit_radius`."""

    node_id: str = "edit_radius.owner_boundary"
    display_name: str = "OwnerBoundary"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
