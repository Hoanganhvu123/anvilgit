"""AnvilGit component node `registry_oci.sbom_attach`."""

from __future__ import annotations

from ..base import RegistryOciComponentBase


class RegistryOciSbomAttachNode(RegistryOciComponentBase):
    """Implements the `sbom_attach` workflow node in category `registry_oci`."""

    node_id: str = "registry_oci.sbom_attach"
    display_name: str = "SbomAttach"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
