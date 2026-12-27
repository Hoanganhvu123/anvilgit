"""AnvilGit component node `bisect.isolate_culprit`."""

from __future__ import annotations

from ..base import BisectComponentBase


class BisectIsolateCulpritNode(BisectComponentBase):
    """Implements the `isolate_culprit` workflow node in category `bisect`."""

    node_id: str = "bisect.isolate_culprit"
    display_name: str = "IsolateCulprit"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
