"""AnvilGit component node `agent_trails.rubric_eval`."""

from __future__ import annotations

from ..base import AgentTrailsComponentBase


class AgentTrailsRubricEvalNode(AgentTrailsComponentBase):
    """Implements the `rubric_eval` workflow node in category `agent_trails`."""

    node_id: str = "agent_trails.rubric_eval"
    display_name: str = "RubricEval"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
