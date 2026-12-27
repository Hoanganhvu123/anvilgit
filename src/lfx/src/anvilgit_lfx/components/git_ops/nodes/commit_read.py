"""AnvilGit component node `git_ops.commit_read`."""

from __future__ import annotations

from ..base import GitOpsComponentBase


class GitOpsCommitReadNode(GitOpsComponentBase):
    """Implements the `commit_read` workflow node in category `git_ops`."""

    node_id: str = "git_ops.commit_read"
    display_name: str = "CommitRead"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
