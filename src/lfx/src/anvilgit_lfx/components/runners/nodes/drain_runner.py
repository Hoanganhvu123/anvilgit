"""AnvilGit component node `runners.drain_runner`."""

from __future__ import annotations

from ..base import RunnersComponentBase


class RunnersDrainRunnerNode(RunnersComponentBase):
    """Implements the `drain_runner` workflow node in category `runners`."""

    node_id: str = "runners.drain_runner"
    display_name: str = "DrainRunner"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
