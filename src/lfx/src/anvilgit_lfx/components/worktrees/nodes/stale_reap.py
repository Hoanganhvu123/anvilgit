"""AnvilGit component node `worktrees.stale_reap`."""

from __future__ import annotations

from ..base import WorktreesComponentBase


class WorktreesStaleReapNode(WorktreesComponentBase):
    """Implements the `stale_reap` workflow node in category `worktrees`."""

    node_id: str = "worktrees.stale_reap"
    display_name: str = "StaleReap"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
