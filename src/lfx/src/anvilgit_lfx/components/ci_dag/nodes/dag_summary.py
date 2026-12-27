"""AnvilGit component node `ci_dag.dag_summary`."""

from __future__ import annotations

from ..base import CiDagComponentBase


class CiDagDagSummaryNode(CiDagComponentBase):
    """Implements the `dag_summary` workflow node in category `ci_dag`."""

    node_id: str = "ci_dag.dag_summary"
    display_name: str = "DagSummary"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
