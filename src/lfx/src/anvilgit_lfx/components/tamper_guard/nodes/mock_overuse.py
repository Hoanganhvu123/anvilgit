"""AnvilGit component node `tamper_guard.mock_overuse`."""

from __future__ import annotations

from ..base import TamperGuardComponentBase


class TamperGuardMockOveruseNode(TamperGuardComponentBase):
    """Implements the `mock_overuse` workflow node in category `tamper_guard`."""

    node_id: str = "tamper_guard.mock_overuse"
    display_name: str = "MockOveruse"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
