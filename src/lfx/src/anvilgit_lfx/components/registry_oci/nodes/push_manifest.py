"""AnvilGit component node `registry_oci.push_manifest`."""

from __future__ import annotations

from ..base import RegistryOciComponentBase


class RegistryOciPushManifestNode(RegistryOciComponentBase):
    """Implements the `push_manifest` workflow node in category `registry_oci`."""

    node_id: str = "registry_oci.push_manifest"
    display_name: str = "PushManifest"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
