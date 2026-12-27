"""AnvilGit component node `audit_chain.event_build`."""

from __future__ import annotations

from ..base import AuditChainComponentBase


class AuditChainEventBuildNode(AuditChainComponentBase):
    """Implements the `event_build` workflow node in category `audit_chain`."""

    node_id: str = "audit_chain.event_build"
    display_name: str = "EventBuild"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
