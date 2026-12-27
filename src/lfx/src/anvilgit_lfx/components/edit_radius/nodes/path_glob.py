"""AnvilGit component node `edit_radius.path_glob`."""

from __future__ import annotations

from ..base import EditRadiusComponentBase


class EditRadiusPathGlobNode(EditRadiusComponentBase):
    """Implements the `path_glob` workflow node in category `edit_radius`."""

    node_id: str = "edit_radius.path_glob"
    display_name: str = "PathGlob"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
