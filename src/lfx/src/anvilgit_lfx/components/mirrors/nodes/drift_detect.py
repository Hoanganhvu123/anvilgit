"""AnvilGit component node `mirrors.drift_detect`."""

from __future__ import annotations

from ..base import MirrorsComponentBase


class MirrorsDriftDetectNode(MirrorsComponentBase):
    """Implements the `drift_detect` workflow node in category `mirrors`."""

    node_id: str = "mirrors.drift_detect"
    display_name: str = "DriftDetect"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
