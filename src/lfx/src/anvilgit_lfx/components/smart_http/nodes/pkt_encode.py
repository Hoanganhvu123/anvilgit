"""AnvilGit component node `smart_http.pkt_encode`."""

from __future__ import annotations

from ..base import SmartHttpComponentBase


class SmartHttpPktEncodeNode(SmartHttpComponentBase):
    """Implements the `pkt_encode` workflow node in category `smart_http`."""

    node_id: str = "smart_http.pkt_encode"
    display_name: str = "PktEncode"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
