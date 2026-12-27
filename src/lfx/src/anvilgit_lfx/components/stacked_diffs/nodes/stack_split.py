"""AnvilGit component node `stacked_diffs.stack_split`."""

from __future__ import annotations

from ..base import StackedDiffsComponentBase


class StackedDiffsStackSplitNode(StackedDiffsComponentBase):
    """Implements the `stack_split` workflow node in category `stacked_diffs`."""

    node_id: str = "stacked_diffs.stack_split"
    display_name: str = "StackSplit"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
