"""AnvilGit component node `edit_radius.module_fanout`."""

from __future__ import annotations

from ..base import EditRadiusComponentBase


class EditRadiusModuleFanoutNode(EditRadiusComponentBase):
    """Implements the `module_fanout` workflow node in category `edit_radius`."""

    node_id: str = "edit_radius.module_fanout"
    display_name: str = "ModuleFanout"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
