"""AnvilGit component node `worktrees.worktree_unlock`."""

from __future__ import annotations

from ..base import WorktreesComponentBase


class WorktreesWorktreeUnlockNode(WorktreesComponentBase):
    """Implements the `worktree_unlock` workflow node in category `worktrees`."""

    node_id: str = "worktrees.worktree_unlock"
    display_name: str = "WorktreeUnlock"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
