"""AnvilGit component node `stacked_diffs.stack_sync`."""

from __future__ import annotations

from ..base import StackedDiffsComponentBase


class StackedDiffsStackSyncNode(StackedDiffsComponentBase):
    """Implements the `stack_sync` workflow node in category `stacked_diffs`."""

    node_id: str = "stacked_diffs.stack_sync"
    display_name: str = "StackSync"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
