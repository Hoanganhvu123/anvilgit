"""AnvilGit component node `git_ops.ref_lookup`."""

from __future__ import annotations

from ..base import GitOpsComponentBase


class GitOpsRefLookupNode(GitOpsComponentBase):
    """Implements the `ref_lookup` workflow node in category `git_ops`."""

    node_id: str = "git_ops.ref_lookup"
    display_name: str = "RefLookup"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
