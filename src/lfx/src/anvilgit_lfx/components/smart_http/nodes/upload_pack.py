"""AnvilGit component node `smart_http.upload_pack`."""

from __future__ import annotations

from ..base import SmartHttpComponentBase


class SmartHttpUploadPackNode(SmartHttpComponentBase):
    """Implements the `upload_pack` workflow node in category `smart_http`."""

    node_id: str = "smart_http.upload_pack"
    display_name: str = "UploadPack"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
