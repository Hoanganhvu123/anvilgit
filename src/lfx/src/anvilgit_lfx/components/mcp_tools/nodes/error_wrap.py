"""AnvilGit component node `mcp_tools.error_wrap`."""

from __future__ import annotations

from ..base import McpToolsComponentBase


class McpToolsErrorWrapNode(McpToolsComponentBase):
    """Implements the `error_wrap` workflow node in category `mcp_tools`."""

    node_id: str = "mcp_tools.error_wrap"
    display_name: str = "ErrorWrap"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
