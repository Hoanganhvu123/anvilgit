"""AnvilGit component node `secret_scan.allowlist_check`."""

from __future__ import annotations

from ..base import SecretScanComponentBase


class SecretScanAllowlistCheckNode(SecretScanComponentBase):
    """Implements the `allowlist_check` workflow node in category `secret_scan`."""

    node_id: str = "secret_scan.allowlist_check"
    display_name: str = "AllowlistCheck"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
