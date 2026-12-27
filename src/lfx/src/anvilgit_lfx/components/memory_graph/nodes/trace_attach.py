"""AnvilGit component node `memory_graph.trace_attach`."""

from __future__ import annotations

from ..base import MemoryGraphComponentBase


class MemoryGraphTraceAttachNode(MemoryGraphComponentBase):
    """Implements the `trace_attach` workflow node in category `memory_graph`."""

    node_id: str = "memory_graph.trace_attach"
    display_name: str = "TraceAttach"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
