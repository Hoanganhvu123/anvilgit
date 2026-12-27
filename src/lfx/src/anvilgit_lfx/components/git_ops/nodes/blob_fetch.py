"""AnvilGit component node `git_ops.blob_fetch`."""

from __future__ import annotations

from ..base import GitOpsComponentBase


class GitOpsBlobFetchNode(GitOpsComponentBase):
    """Implements the `blob_fetch` workflow node in category `git_ops`."""

    node_id: str = "git_ops.blob_fetch"
    display_name: str = "BlobFetch"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
