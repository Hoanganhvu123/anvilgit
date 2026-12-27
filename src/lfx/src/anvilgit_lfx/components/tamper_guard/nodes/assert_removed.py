"""AnvilGit component node `tamper_guard.assert_removed`."""

from __future__ import annotations

from ..base import TamperGuardComponentBase


class TamperGuardAssertRemovedNode(TamperGuardComponentBase):
    """Implements the `assert_removed` workflow node in category `tamper_guard`."""

    node_id: str = "tamper_guard.assert_removed"
    display_name: str = "AssertRemoved"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
