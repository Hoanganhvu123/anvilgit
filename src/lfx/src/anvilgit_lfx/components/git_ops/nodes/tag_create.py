"""AnvilGit component node `git_ops.tag_create`."""

from __future__ import annotations

from ..base import GitOpsComponentBase


class GitOpsTagCreateNode(GitOpsComponentBase):
    """Implements the `tag_create` workflow node in category `git_ops`."""

    node_id: str = "git_ops.tag_create"
    display_name: str = "TagCreate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
