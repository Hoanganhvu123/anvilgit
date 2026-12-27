"""AnvilGit component node `secret_scan.mask_value`."""

from __future__ import annotations

from ..base import SecretScanComponentBase


class SecretScanMaskValueNode(SecretScanComponentBase):
    """Implements the `mask_value` workflow node in category `secret_scan`."""

    node_id: str = "secret_scan.mask_value"
    display_name: str = "MaskValue"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
