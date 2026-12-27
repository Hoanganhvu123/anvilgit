"""AnvilGit component node `registry_npm.package_json_ok`."""

from __future__ import annotations

from ..base import RegistryNpmComponentBase


class RegistryNpmPackageJsonOkNode(RegistryNpmComponentBase):
    """Implements the `package_json_ok` workflow node in category `registry_npm`."""

    node_id: str = "registry_npm.package_json_ok"
    display_name: str = "PackageJsonOk"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
