"""AnvilGit component node `mirrors.push_update`."""

from __future__ import annotations

from ..base import MirrorsComponentBase


class MirrorsPushUpdateNode(MirrorsComponentBase):
    """Implements the `push_update` workflow node in category `mirrors`."""

    node_id: str = "mirrors.push_update"
    display_name: str = "PushUpdate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
