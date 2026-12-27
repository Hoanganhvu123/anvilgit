"""AnvilGit component node `runners.runner_probe`."""

from __future__ import annotations

from ..base import RunnersComponentBase


class RunnersRunnerProbeNode(RunnersComponentBase):
    """Implements the `runner_probe` workflow node in category `runners`."""

    node_id: str = "runners.runner_probe"
    display_name: str = "RunnerProbe"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
