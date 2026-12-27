"""AnvilGit component node `runners.lease_release`."""

from __future__ import annotations

from ..base import RunnersComponentBase


class RunnersLeaseReleaseNode(RunnersComponentBase):
    """Implements the `lease_release` workflow node in category `runners`."""

    node_id: str = "runners.lease_release"
    display_name: str = "LeaseRelease"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
