"""AnvilGit component node `runners.lease_acquire`."""

from __future__ import annotations

from ..base import RunnersComponentBase


class RunnersLeaseAcquireNode(RunnersComponentBase):
    """Implements the `lease_acquire` workflow node in category `runners`."""

    node_id: str = "runners.lease_acquire"
    display_name: str = "LeaseAcquire"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
