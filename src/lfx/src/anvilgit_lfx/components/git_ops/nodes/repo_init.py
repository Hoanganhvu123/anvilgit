"""AnvilGit component node `git_ops.repo_init`."""

from __future__ import annotations

from ..base import GitOpsComponentBase


class GitOpsRepoInitNode(GitOpsComponentBase):
    """Implements the `repo_init` workflow node in category `git_ops`."""

    node_id: str = "git_ops.repo_init"
    display_name: str = "RepoInit"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
