"""AnvilGit component node `audit_chain.chain_append`."""

from __future__ import annotations

from ..base import AuditChainComponentBase


class AuditChainChainAppendNode(AuditChainComponentBase):
    """Implements the `chain_append` workflow node in category `audit_chain`."""

    node_id: str = "audit_chain.chain_append"
    display_name: str = "ChainAppend"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
