"""AnvilGit component node `stacked_diffs.stack_create`."""

from __future__ import annotations

from ..base import StackedDiffsComponentBase


class StackedDiffsStackCreateNode(StackedDiffsComponentBase):
    """Implements the `stack_create` workflow node in category `stacked_diffs`."""

    node_id: str = "stacked_diffs.stack_create"
    display_name: str = "StackCreate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
