"""AnvilGit component node `mcp_tools.invoke_audit`."""

from __future__ import annotations

from ..base import McpToolsComponentBase


class McpToolsInvokeAuditNode(McpToolsComponentBase):
    """Implements the `invoke_audit` workflow node in category `mcp_tools`."""

    node_id: str = "mcp_tools.invoke_audit"
    display_name: str = "InvokeAudit"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
