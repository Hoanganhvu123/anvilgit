"""AnvilGit component node `git_ops.gc_trigger`."""

from __future__ import annotations

from ..base import GitOpsComponentBase


class GitOpsGcTriggerNode(GitOpsComponentBase):
    """Implements the `gc_trigger` workflow node in category `git_ops`."""

    node_id: str = "git_ops.gc_trigger"
    display_name: str = "GcTrigger"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
