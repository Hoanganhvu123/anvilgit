"""AnvilGit component node `registry_cargo.publish_crate`."""

from __future__ import annotations

from ..base import RegistryCargoComponentBase


class RegistryCargoPublishCrateNode(RegistryCargoComponentBase):
    """Implements the `publish_crate` workflow node in category `registry_cargo`."""

    node_id: str = "registry_cargo.publish_crate"
    display_name: str = "PublishCrate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
