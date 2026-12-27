"""AnvilGit component node `audit_chain.tamper_locate`."""

from __future__ import annotations

from ..base import AuditChainComponentBase


class AuditChainTamperLocateNode(AuditChainComponentBase):
    """Implements the `tamper_locate` workflow node in category `audit_chain`."""

    node_id: str = "audit_chain.tamper_locate"
    display_name: str = "TamperLocate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
