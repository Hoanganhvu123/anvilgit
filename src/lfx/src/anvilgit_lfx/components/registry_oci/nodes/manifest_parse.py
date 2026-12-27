"""AnvilGit component node `registry_oci.manifest_parse`."""

from __future__ import annotations

from ..base import RegistryOciComponentBase


class RegistryOciManifestParseNode(RegistryOciComponentBase):
    """Implements the `manifest_parse` workflow node in category `registry_oci`."""

    node_id: str = "registry_oci.manifest_parse"
    display_name: str = "ManifestParse"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
