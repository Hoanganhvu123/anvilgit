"""AnvilGit component node `branch_policy.sign_required`."""

from __future__ import annotations

from ..base import BranchPolicyComponentBase


class BranchPolicySignRequiredNode(BranchPolicyComponentBase):
    """Implements the `sign_required` workflow node in category `branch_policy`."""

    node_id: str = "branch_policy.sign_required"
    display_name: str = "SignRequired"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
