"""AnvilGit component node `mcp_tools.arg_validate`."""

from __future__ import annotations

from ..base import McpToolsComponentBase


class McpToolsArgValidateNode(McpToolsComponentBase):
    """Implements the `arg_validate` workflow node in category `mcp_tools`."""

    node_id: str = "mcp_tools.arg_validate"
    display_name: str = "ArgValidate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
