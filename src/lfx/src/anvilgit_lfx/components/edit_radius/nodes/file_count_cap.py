"""AnvilGit component node `edit_radius.file_count_cap`."""

from __future__ import annotations

from ..base import EditRadiusComponentBase


class EditRadiusFileCountCapNode(EditRadiusComponentBase):
    """Implements the `file_count_cap` workflow node in category `edit_radius`."""

    node_id: str = "edit_radius.file_count_cap"
    display_name: str = "FileCountCap"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
