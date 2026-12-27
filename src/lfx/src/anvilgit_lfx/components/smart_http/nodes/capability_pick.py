"""AnvilGit component node `smart_http.capability_pick`."""

from __future__ import annotations

from ..base import SmartHttpComponentBase


class SmartHttpCapabilityPickNode(SmartHttpComponentBase):
    """Implements the `capability_pick` workflow node in category `smart_http`."""

    node_id: str = "smart_http.capability_pick"
    display_name: str = "CapabilityPick"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
