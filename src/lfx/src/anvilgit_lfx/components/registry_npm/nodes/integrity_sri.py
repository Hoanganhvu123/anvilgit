"""AnvilGit component node `registry_npm.integrity_sri`."""

from __future__ import annotations

from ..base import RegistryNpmComponentBase


class RegistryNpmIntegritySriNode(RegistryNpmComponentBase):
    """Implements the `integrity_sri` workflow node in category `registry_npm`."""

    node_id: str = "registry_npm.integrity_sri"
    display_name: str = "IntegritySri"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
