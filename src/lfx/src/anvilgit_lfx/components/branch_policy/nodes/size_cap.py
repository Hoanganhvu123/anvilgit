"""AnvilGit component node `branch_policy.size_cap`."""

from __future__ import annotations

from ..base import BranchPolicyComponentBase


class BranchPolicySizeCapNode(BranchPolicyComponentBase):
    """Implements the `size_cap` workflow node in category `branch_policy`."""

    node_id: str = "branch_policy.size_cap"
    display_name: str = "SizeCap"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
