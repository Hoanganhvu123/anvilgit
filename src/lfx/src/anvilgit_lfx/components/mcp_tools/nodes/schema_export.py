"""AnvilGit component node `mcp_tools.schema_export`."""

from __future__ import annotations

from ..base import McpToolsComponentBase


class McpToolsSchemaExportNode(McpToolsComponentBase):
    """Implements the `schema_export` workflow node in category `mcp_tools`."""

    node_id: str = "mcp_tools.schema_export"
    display_name: str = "SchemaExport"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
