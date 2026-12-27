"""AnvilGit component node `memory_graph.edge_query`."""

from __future__ import annotations

from ..base import MemoryGraphComponentBase


class MemoryGraphEdgeQueryNode(MemoryGraphComponentBase):
    """Implements the `edge_query` workflow node in category `memory_graph`."""

    node_id: str = "memory_graph.edge_query"
    display_name: str = "EdgeQuery"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
