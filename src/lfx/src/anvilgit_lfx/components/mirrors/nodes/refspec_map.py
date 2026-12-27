"""AnvilGit component node `mirrors.refspec_map`."""

from __future__ import annotations

from ..base import MirrorsComponentBase


class MirrorsRefspecMapNode(MirrorsComponentBase):
    """Implements the `refspec_map` workflow node in category `mirrors`."""

    node_id: str = "mirrors.refspec_map"
    display_name: str = "RefspecMap"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
