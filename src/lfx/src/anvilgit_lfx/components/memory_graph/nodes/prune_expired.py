"""AnvilGit component node `memory_graph.prune_expired`."""

from __future__ import annotations

from ..base import MemoryGraphComponentBase


class MemoryGraphPruneExpiredNode(MemoryGraphComponentBase):
    """Implements the `prune_expired` workflow node in category `memory_graph`."""

    node_id: str = "memory_graph.prune_expired"
    display_name: str = "PruneExpired"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
