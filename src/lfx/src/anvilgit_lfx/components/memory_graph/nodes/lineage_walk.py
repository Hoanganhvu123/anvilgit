"""AnvilGit component node `memory_graph.lineage_walk`."""

from __future__ import annotations

from ..base import MemoryGraphComponentBase


class MemoryGraphLineageWalkNode(MemoryGraphComponentBase):
    """Implements the `lineage_walk` workflow node in category `memory_graph`."""

    node_id: str = "memory_graph.lineage_walk"
    display_name: str = "LineageWalk"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
