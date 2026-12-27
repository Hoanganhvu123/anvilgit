"""AnvilGit component node `worktrees.worktree_lock`."""

from __future__ import annotations

from ..base import WorktreesComponentBase


class WorktreesWorktreeLockNode(WorktreesComponentBase):
    """Implements the `worktree_lock` workflow node in category `worktrees`."""

    node_id: str = "worktrees.worktree_lock"
    display_name: str = "WorktreeLock"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
