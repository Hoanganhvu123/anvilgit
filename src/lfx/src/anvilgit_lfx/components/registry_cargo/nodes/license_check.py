"""AnvilGit component node `registry_cargo.license_check`."""

from __future__ import annotations

from ..base import RegistryCargoComponentBase


class RegistryCargoLicenseCheckNode(RegistryCargoComponentBase):
    """Implements the `license_check` workflow node in category `registry_cargo`."""

    node_id: str = "registry_cargo.license_check"
    display_name: str = "LicenseCheck"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
