"""AnvilGit component node `runners.log_stream`."""

from __future__ import annotations

from ..base import RunnersComponentBase


class RunnersLogStreamNode(RunnersComponentBase):
    """Implements the `log_stream` workflow node in category `runners`."""

    node_id: str = "runners.log_stream"
    display_name: str = "LogStream"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
