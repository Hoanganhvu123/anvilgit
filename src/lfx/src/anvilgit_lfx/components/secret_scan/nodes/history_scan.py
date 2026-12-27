"""AnvilGit component node `secret_scan.history_scan`."""

from __future__ import annotations

from ..base import SecretScanComponentBase


class SecretScanHistoryScanNode(SecretScanComponentBase):
    """Implements the `history_scan` workflow node in category `secret_scan`."""

    node_id: str = "secret_scan.history_scan"
    display_name: str = "HistoryScan"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
