"""AnvilGit component node `tamper_guard.skip_added`."""

from __future__ import annotations

from ..base import TamperGuardComponentBase


class TamperGuardSkipAddedNode(TamperGuardComponentBase):
    """Implements the `skip_added` workflow node in category `tamper_guard`."""

    node_id: str = "tamper_guard.skip_added"
    display_name: str = "SkipAdded"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
