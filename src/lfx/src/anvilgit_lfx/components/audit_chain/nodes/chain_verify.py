"""AnvilGit component node `audit_chain.chain_verify`."""

from __future__ import annotations

from ..base import AuditChainComponentBase


class AuditChainChainVerifyNode(AuditChainComponentBase):
    """Implements the `chain_verify` workflow node in category `audit_chain`."""

    node_id: str = "audit_chain.chain_verify"
    display_name: str = "ChainVerify"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
