"""AnvilGit component node `mcp_tools.result_cap`."""

from __future__ import annotations

from ..base import McpToolsComponentBase


class McpToolsResultCapNode(McpToolsComponentBase):
    """Implements the `result_cap` workflow node in category `mcp_tools`."""

    node_id: str = "mcp_tools.result_cap"
    display_name: str = "ResultCap"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
