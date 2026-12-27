"""AnvilGit component node `runners.sandbox_boot`."""

from __future__ import annotations

from ..base import RunnersComponentBase


class RunnersSandboxBootNode(RunnersComponentBase):
    """Implements the `sandbox_boot` workflow node in category `runners`."""

    node_id: str = "runners.sandbox_boot"
    display_name: str = "SandboxBoot"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
