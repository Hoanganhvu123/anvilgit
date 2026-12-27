"""AnvilGit component node `registry_oci.layer_index`."""

from __future__ import annotations

from ..base import RegistryOciComponentBase


class RegistryOciLayerIndexNode(RegistryOciComponentBase):
    """Implements the `layer_index` workflow node in category `registry_oci`."""

    node_id: str = "registry_oci.layer_index"
    display_name: str = "LayerIndex"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
