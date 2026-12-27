"""AnvilGit component node `branch_policy.actor_allow`."""

from __future__ import annotations

from ..base import BranchPolicyComponentBase


class BranchPolicyActorAllowNode(BranchPolicyComponentBase):
    """Implements the `actor_allow` workflow node in category `branch_policy`."""

    node_id: str = "branch_policy.actor_allow"
    display_name: str = "ActorAllow"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
