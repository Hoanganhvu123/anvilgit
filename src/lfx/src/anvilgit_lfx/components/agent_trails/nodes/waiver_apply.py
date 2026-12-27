"""AnvilGit component node `agent_trails.waiver_apply`."""

from __future__ import annotations

from ..base import AgentTrailsComponentBase


class AgentTrailsWaiverApplyNode(AgentTrailsComponentBase):
    """Implements the `waiver_apply` workflow node in category `agent_trails`."""

    node_id: str = "agent_trails.waiver_apply"
    display_name: str = "WaiverApply"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
