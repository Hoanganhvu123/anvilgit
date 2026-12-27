"""AnvilGit component node `agent_trails.gate_decide`."""

from __future__ import annotations

from ..base import AgentTrailsComponentBase


class AgentTrailsGateDecideNode(AgentTrailsComponentBase):
    """Implements the `gate_decide` workflow node in category `agent_trails`."""

    node_id: str = "agent_trails.gate_decide"
    display_name: str = "GateDecide"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
