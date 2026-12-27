"""AnvilGit component node `worktrees.worktree_create`."""

from __future__ import annotations

from ..base import WorktreesComponentBase


class WorktreesWorktreeCreateNode(WorktreesComponentBase):
    """Implements the `worktree_create` workflow node in category `worktrees`."""

    node_id: str = "worktrees.worktree_create"
    display_name: str = "WorktreeCreate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
