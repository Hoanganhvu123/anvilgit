"""AnvilGit component node `tamper_guard.snapshot_rewritten`."""

from __future__ import annotations

from ..base import TamperGuardComponentBase


class TamperGuardSnapshotRewrittenNode(TamperGuardComponentBase):
    """Implements the `snapshot_rewritten` workflow node in category `tamper_guard`."""

    node_id: str = "tamper_guard.snapshot_rewritten"
    display_name: str = "SnapshotRewritten"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
