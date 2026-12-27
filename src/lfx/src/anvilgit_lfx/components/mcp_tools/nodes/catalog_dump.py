"""AnvilGit component node `mcp_tools.catalog_dump`."""

from __future__ import annotations

from ..base import McpToolsComponentBase


class McpToolsCatalogDumpNode(McpToolsComponentBase):
    """Implements the `catalog_dump` workflow node in category `mcp_tools`."""

    node_id: str = "mcp_tools.catalog_dump"
    display_name: str = "CatalogDump"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
