"""AnvilGit component node `registry_oci.cosign_check`."""

from __future__ import annotations

from ..base import RegistryOciComponentBase


class RegistryOciCosignCheckNode(RegistryOciComponentBase):
    """Implements the `cosign_check` workflow node in category `registry_oci`."""

    node_id: str = "registry_oci.cosign_check"
    display_name: str = "CosignCheck"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
