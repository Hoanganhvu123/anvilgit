"""AnvilGit component node `audit_chain.merkle_root`."""

from __future__ import annotations

from ..base import AuditChainComponentBase


class AuditChainMerkleRootNode(AuditChainComponentBase):
    """Implements the `merkle_root` workflow node in category `audit_chain`."""

    node_id: str = "audit_chain.merkle_root"
    display_name: str = "MerkleRoot"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
