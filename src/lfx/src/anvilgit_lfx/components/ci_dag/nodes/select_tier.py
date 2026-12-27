"""AnvilGit component node `ci_dag.select_tier`."""

from __future__ import annotations

from ..base import CiDagComponentBase


class CiDagSelectTierNode(CiDagComponentBase):
    """Implements the `select_tier` workflow node in category `ci_dag`."""

    node_id: str = "ci_dag.select_tier"
    display_name: str = "SelectTier"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
