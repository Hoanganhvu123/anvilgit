"""AnvilGit component node `branch_policy.pattern_match`."""

from __future__ import annotations

from ..base import BranchPolicyComponentBase


class BranchPolicyPatternMatchNode(BranchPolicyComponentBase):
    """Implements the `pattern_match` workflow node in category `branch_policy`."""

    node_id: str = "branch_policy.pattern_match"
    display_name: str = "PatternMatch"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
