"""AnvilGit component node `secret_scan.entropy_calc`."""

from __future__ import annotations

from ..base import SecretScanComponentBase


class SecretScanEntropyCalcNode(SecretScanComponentBase):
    """Implements the `entropy_calc` workflow node in category `secret_scan`."""

    node_id: str = "secret_scan.entropy_calc"
    display_name: str = "EntropyCalc"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
