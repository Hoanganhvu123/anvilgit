"""AnvilGit component node `branch_policy.waiver_verify`."""

from __future__ import annotations

from ..base import BranchPolicyComponentBase


class BranchPolicyWaiverVerifyNode(BranchPolicyComponentBase):
    """Implements the `waiver_verify` workflow node in category `branch_policy`."""

    node_id: str = "branch_policy.waiver_verify"
    display_name: str = "WaiverVerify"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
