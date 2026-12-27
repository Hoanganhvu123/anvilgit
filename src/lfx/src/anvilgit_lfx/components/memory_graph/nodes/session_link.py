"""AnvilGit component node `memory_graph.session_link`."""

from __future__ import annotations

from ..base import MemoryGraphComponentBase


class MemoryGraphSessionLinkNode(MemoryGraphComponentBase):
    """Implements the `session_link` workflow node in category `memory_graph`."""

    node_id: str = "memory_graph.session_link"
    display_name: str = "SessionLink"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
