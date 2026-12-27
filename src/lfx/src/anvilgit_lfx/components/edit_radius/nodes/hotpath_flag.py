"""AnvilGit component node `edit_radius.hotpath_flag`."""

from __future__ import annotations

from ..base import EditRadiusComponentBase


class EditRadiusHotpathFlagNode(EditRadiusComponentBase):
    """Implements the `hotpath_flag` workflow node in category `edit_radius`."""

    node_id: str = "edit_radius.hotpath_flag"
    display_name: str = "HotpathFlag"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
