"""AnvilGit component node `registry_npm.tarball_pack`."""

from __future__ import annotations

from ..base import RegistryNpmComponentBase


class RegistryNpmTarballPackNode(RegistryNpmComponentBase):
    """Implements the `tarball_pack` workflow node in category `registry_npm`."""

    node_id: str = "registry_npm.tarball_pack"
    display_name: str = "TarballPack"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
