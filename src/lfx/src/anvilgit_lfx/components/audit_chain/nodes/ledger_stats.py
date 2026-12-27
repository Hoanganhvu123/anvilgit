"""AnvilGit component node `audit_chain.ledger_stats`."""

from __future__ import annotations

from ..base import AuditChainComponentBase


class AuditChainLedgerStatsNode(AuditChainComponentBase):
    """Implements the `ledger_stats` workflow node in category `audit_chain`."""

    node_id: str = "audit_chain.ledger_stats"
    display_name: str = "LedgerStats"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
