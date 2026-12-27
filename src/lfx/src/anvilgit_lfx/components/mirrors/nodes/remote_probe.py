"""AnvilGit component node `mirrors.remote_probe`."""

from __future__ import annotations

from ..base import MirrorsComponentBase


class MirrorsRemoteProbeNode(MirrorsComponentBase):
    """Implements the `remote_probe` workflow node in category `mirrors`."""

    node_id: str = "mirrors.remote_probe"
    display_name: str = "RemoteProbe"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
