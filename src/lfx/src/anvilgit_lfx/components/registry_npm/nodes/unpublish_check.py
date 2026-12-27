"""AnvilGit component node `registry_npm.unpublish_check`."""

from __future__ import annotations

from ..base import RegistryNpmComponentBase


class RegistryNpmUnpublishCheckNode(RegistryNpmComponentBase):
    """Implements the `unpublish_check` workflow node in category `registry_npm`."""

    node_id: str = "registry_npm.unpublish_check"
    display_name: str = "UnpublishCheck"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
