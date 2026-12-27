"""AnvilGit component node `audit_chain.export_bundle`."""

from __future__ import annotations

from ..base import AuditChainComponentBase


class AuditChainExportBundleNode(AuditChainComponentBase):
    """Implements the `export_bundle` workflow node in category `audit_chain`."""

    node_id: str = "audit_chain.export_bundle"
    display_name: str = "ExportBundle"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
