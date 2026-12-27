"""AnvilGit component node `mirrors.conflict_flag`."""

from __future__ import annotations

from ..base import MirrorsComponentBase


class MirrorsConflictFlagNode(MirrorsComponentBase):
    """Implements the `conflict_flag` workflow node in category `mirrors`."""

    node_id: str = "mirrors.conflict_flag"
    display_name: str = "ConflictFlag"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
