"""AnvilGit component node `branch_policy.ff_only_guard`."""

from __future__ import annotations

from ..base import BranchPolicyComponentBase


class BranchPolicyFfOnlyGuardNode(BranchPolicyComponentBase):
    """Implements the `ff_only_guard` workflow node in category `branch_policy`."""

    node_id: str = "branch_policy.ff_only_guard"
    display_name: str = "FfOnlyGuard"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
