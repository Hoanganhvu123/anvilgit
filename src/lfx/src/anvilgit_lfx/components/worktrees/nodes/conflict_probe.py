"""AnvilGit component node `worktrees.conflict_probe`."""

from __future__ import annotations

from ..base import WorktreesComponentBase


class WorktreesConflictProbeNode(WorktreesComponentBase):
    """Implements the `conflict_probe` workflow node in category `worktrees`."""

    node_id: str = "worktrees.conflict_probe"
    display_name: str = "ConflictProbe"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
