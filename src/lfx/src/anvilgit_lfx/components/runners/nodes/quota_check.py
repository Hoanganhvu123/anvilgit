"""AnvilGit component node `runners.quota_check`."""

from __future__ import annotations

from ..base import RunnersComponentBase


class RunnersQuotaCheckNode(RunnersComponentBase):
    """Implements the `quota_check` workflow node in category `runners`."""

    node_id: str = "runners.quota_check"
    display_name: str = "QuotaCheck"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
