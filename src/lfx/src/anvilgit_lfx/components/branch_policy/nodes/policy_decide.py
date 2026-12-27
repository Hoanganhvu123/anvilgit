"""AnvilGit component node `branch_policy.policy_decide`."""

from __future__ import annotations

from ..base import BranchPolicyComponentBase


class BranchPolicyPolicyDecideNode(BranchPolicyComponentBase):
    """Implements the `policy_decide` workflow node in category `branch_policy`."""

    node_id: str = "branch_policy.policy_decide"
    display_name: str = "PolicyDecide"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
