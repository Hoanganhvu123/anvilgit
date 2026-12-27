"""AnvilGit component node `mirrors.sync_report`."""

from __future__ import annotations

from ..base import MirrorsComponentBase


class MirrorsSyncReportNode(MirrorsComponentBase):
    """Implements the `sync_report` workflow node in category `mirrors`."""

    node_id: str = "mirrors.sync_report"
    display_name: str = "SyncReport"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
