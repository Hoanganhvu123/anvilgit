"""AnvilGit component node `memory_graph.graph_export`."""

from __future__ import annotations

from ..base import MemoryGraphComponentBase


class MemoryGraphGraphExportNode(MemoryGraphComponentBase):
    """Implements the `graph_export` workflow node in category `memory_graph`."""

    node_id: str = "memory_graph.graph_export"
    display_name: str = "GraphExport"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
