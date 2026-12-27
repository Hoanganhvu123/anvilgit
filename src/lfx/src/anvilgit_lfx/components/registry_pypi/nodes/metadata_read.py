"""AnvilGit component node `registry_pypi.metadata_read`."""

from __future__ import annotations

from ..base import RegistryPypiComponentBase


class RegistryPypiMetadataReadNode(RegistryPypiComponentBase):
    """Implements the `metadata_read` workflow node in category `registry_pypi`."""

    node_id: str = "registry_pypi.metadata_read"
    display_name: str = "MetadataRead"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
