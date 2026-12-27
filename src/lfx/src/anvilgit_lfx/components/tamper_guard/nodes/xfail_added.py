"""AnvilGit component node `tamper_guard.xfail_added`."""

from __future__ import annotations

from ..base import TamperGuardComponentBase


class TamperGuardXfailAddedNode(TamperGuardComponentBase):
    """Implements the `xfail_added` workflow node in category `tamper_guard`."""

    node_id: str = "tamper_guard.xfail_added"
    display_name: str = "XfailAdded"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
