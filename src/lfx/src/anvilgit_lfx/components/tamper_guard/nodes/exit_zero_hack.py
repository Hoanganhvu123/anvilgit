"""AnvilGit component node `tamper_guard.exit_zero_hack`."""

from __future__ import annotations

from ..base import TamperGuardComponentBase


class TamperGuardExitZeroHackNode(TamperGuardComponentBase):
    """Implements the `exit_zero_hack` workflow node in category `tamper_guard`."""

    node_id: str = "tamper_guard.exit_zero_hack"
    display_name: str = "ExitZeroHack"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
