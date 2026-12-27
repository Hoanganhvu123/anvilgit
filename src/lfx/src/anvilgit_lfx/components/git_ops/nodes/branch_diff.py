"""AnvilGit component node `git_ops.branch_diff`."""

from __future__ import annotations

from ..base import GitOpsComponentBase


class GitOpsBranchDiffNode(GitOpsComponentBase):
    """Implements the `branch_diff` workflow node in category `git_ops`."""

    node_id: str = "git_ops.branch_diff"
    display_name: str = "BranchDiff"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
