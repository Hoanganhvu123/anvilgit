"""AnvilGit component node `worktrees.worktree_prune`."""

from __future__ import annotations

from ..base import WorktreesComponentBase


class WorktreesWorktreePruneNode(WorktreesComponentBase):
    """Implements the `worktree_prune` workflow node in category `worktrees`."""

    node_id: str = "worktrees.worktree_prune"
    display_name: str = "WorktreePrune"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
