"""AnvilGit component node `worktrees.lease_renew`."""

from __future__ import annotations

from ..base import WorktreesComponentBase


class WorktreesLeaseRenewNode(WorktreesComponentBase):
    """Implements the `lease_renew` workflow node in category `worktrees`."""

    node_id: str = "worktrees.lease_renew"
    display_name: str = "LeaseRenew"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
