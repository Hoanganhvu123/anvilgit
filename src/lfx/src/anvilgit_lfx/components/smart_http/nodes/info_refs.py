"""AnvilGit component node `smart_http.info_refs`."""

from __future__ import annotations

from ..base import SmartHttpComponentBase


class SmartHttpInfoRefsNode(SmartHttpComponentBase):
    """Implements the `info_refs` workflow node in category `smart_http`."""

    node_id: str = "smart_http.info_refs"
    display_name: str = "InfoRefs"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
