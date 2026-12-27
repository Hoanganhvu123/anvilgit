"""AnvilGit component node `agent_trails.verdict_emit`."""

from __future__ import annotations

from ..base import AgentTrailsComponentBase


class AgentTrailsVerdictEmitNode(AgentTrailsComponentBase):
    """Implements the `verdict_emit` workflow node in category `agent_trails`."""

    node_id: str = "agent_trails.verdict_emit"
    display_name: str = "VerdictEmit"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
