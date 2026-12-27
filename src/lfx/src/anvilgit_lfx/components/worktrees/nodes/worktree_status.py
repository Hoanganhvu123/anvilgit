"""AnvilGit component node `worktrees.worktree_status`."""

from __future__ import annotations

from ..base import WorktreesComponentBase


class WorktreesWorktreeStatusNode(WorktreesComponentBase):
    """Implements the `worktree_status` workflow node in category `worktrees`."""

    node_id: str = "worktrees.worktree_status"
    display_name: str = "WorktreeStatus"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
