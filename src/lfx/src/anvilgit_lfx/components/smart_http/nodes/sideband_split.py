"""AnvilGit component node `smart_http.sideband_split`."""

from __future__ import annotations

from ..base import SmartHttpComponentBase


class SmartHttpSidebandSplitNode(SmartHttpComponentBase):
    """Implements the `sideband_split` workflow node in category `smart_http`."""

    node_id: str = "smart_http.sideband_split"
    display_name: str = "SidebandSplit"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
