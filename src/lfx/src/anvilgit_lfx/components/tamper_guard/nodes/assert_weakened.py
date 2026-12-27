"""AnvilGit component node `tamper_guard.assert_weakened`."""

from __future__ import annotations

from ..base import TamperGuardComponentBase


class TamperGuardAssertWeakenedNode(TamperGuardComponentBase):
    """Implements the `assert_weakened` workflow node in category `tamper_guard`."""

    node_id: str = "tamper_guard.assert_weakened"
    display_name: str = "AssertWeakened"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
