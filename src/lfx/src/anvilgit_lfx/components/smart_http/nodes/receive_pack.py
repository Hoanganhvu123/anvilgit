"""AnvilGit component node `smart_http.receive_pack`."""

from __future__ import annotations

from ..base import SmartHttpComponentBase


class SmartHttpReceivePackNode(SmartHttpComponentBase):
    """Implements the `receive_pack` workflow node in category `smart_http`."""

    node_id: str = "smart_http.receive_pack"
    display_name: str = "ReceivePack"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
