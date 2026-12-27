"""AnvilGit component node `secret_scan.private_key_hit`."""

from __future__ import annotations

from ..base import SecretScanComponentBase


class SecretScanPrivateKeyHitNode(SecretScanComponentBase):
    """Implements the `private_key_hit` workflow node in category `secret_scan`."""

    node_id: str = "secret_scan.private_key_hit"
    display_name: str = "PrivateKeyHit"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
