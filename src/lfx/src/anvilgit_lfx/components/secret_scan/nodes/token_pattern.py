"""AnvilGit component node `secret_scan.token_pattern`."""

from __future__ import annotations

from ..base import SecretScanComponentBase


class SecretScanTokenPatternNode(SecretScanComponentBase):
    """Implements the `token_pattern` workflow node in category `secret_scan`."""

    node_id: str = "secret_scan.token_pattern"
    display_name: str = "TokenPattern"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
