"""AnvilGit component node `secret_scan.scan_report`."""

from __future__ import annotations

from ..base import SecretScanComponentBase


class SecretScanScanReportNode(SecretScanComponentBase):
    """Implements the `scan_report` workflow node in category `secret_scan`."""

    node_id: str = "secret_scan.scan_report"
    display_name: str = "ScanReport"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
