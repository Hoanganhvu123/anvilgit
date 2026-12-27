"""AnvilGit component node `bisect.emit_trace`."""

from __future__ import annotations

from ..base import BisectComponentBase


class BisectEmitTraceNode(BisectComponentBase):
    """Implements the `emit_trace` workflow node in category `bisect`."""

    node_id: str = "bisect.emit_trace"
    display_name: str = "EmitTrace"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
