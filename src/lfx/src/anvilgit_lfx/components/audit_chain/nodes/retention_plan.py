"""AnvilGit component node `audit_chain.retention_plan`."""

from __future__ import annotations

from ..base import AuditChainComponentBase


class AuditChainRetentionPlanNode(AuditChainComponentBase):
    """Implements the `retention_plan` workflow node in category `audit_chain`."""

    node_id: str = "audit_chain.retention_plan"
    display_name: str = "RetentionPlan"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
