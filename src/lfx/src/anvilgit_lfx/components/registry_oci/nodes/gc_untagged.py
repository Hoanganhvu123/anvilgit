"""AnvilGit component node `registry_oci.gc_untagged`."""

from __future__ import annotations

from ..base import RegistryOciComponentBase


class RegistryOciGcUntaggedNode(RegistryOciComponentBase):
    """Implements the `gc_untagged` workflow node in category `registry_oci`."""

    node_id: str = "registry_oci.gc_untagged"
    display_name: str = "GcUntagged"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
