"""AnvilGit component node `agent_trails.trail_open`."""

from __future__ import annotations

from ..base import AgentTrailsComponentBase


class AgentTrailsTrailOpenNode(AgentTrailsComponentBase):
    """Implements the `trail_open` workflow node in category `agent_trails`."""

    node_id: str = "agent_trails.trail_open"
    display_name: str = "TrailOpen"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
