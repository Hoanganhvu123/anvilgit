"""AnvilGit component node `ci_dag.stage_gate`."""

from __future__ import annotations

from ..base import CiDagComponentBase


class CiDagStageGateNode(CiDagComponentBase):
    """Implements the `stage_gate` workflow node in category `ci_dag`."""

    node_id: str = "ci_dag.stage_gate"
    display_name: str = "StageGate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
