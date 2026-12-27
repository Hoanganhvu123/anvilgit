"""AnvilGit component node `stacked_diffs.rebase_plan`."""

from __future__ import annotations

from ..base import StackedDiffsComponentBase


class StackedDiffsRebasePlanNode(StackedDiffsComponentBase):
    """Implements the `rebase_plan` workflow node in category `stacked_diffs`."""

    node_id: str = "stacked_diffs.rebase_plan"
    display_name: str = "RebasePlan"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
