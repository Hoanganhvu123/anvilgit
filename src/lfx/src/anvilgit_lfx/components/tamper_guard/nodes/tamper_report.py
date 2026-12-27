"""AnvilGit component node `tamper_guard.tamper_report`."""

from __future__ import annotations

from ..base import TamperGuardComponentBase


class TamperGuardTamperReportNode(TamperGuardComponentBase):
    """Implements the `tamper_report` workflow node in category `tamper_guard`."""

    node_id: str = "tamper_guard.tamper_report"
    display_name: str = "TamperReport"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
