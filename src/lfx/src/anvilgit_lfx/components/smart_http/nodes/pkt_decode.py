"""AnvilGit component node `smart_http.pkt_decode`."""

from __future__ import annotations

from ..base import SmartHttpComponentBase


class SmartHttpPktDecodeNode(SmartHttpComponentBase):
    """Implements the `pkt_decode` workflow node in category `smart_http`."""

    node_id: str = "smart_http.pkt_decode"
    display_name: str = "PktDecode"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
