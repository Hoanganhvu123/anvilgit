"""AnvilGit component node `registry_npm.semver_guard`."""

from __future__ import annotations

from ..base import RegistryNpmComponentBase


class RegistryNpmSemverGuardNode(RegistryNpmComponentBase):
    """Implements the `semver_guard` workflow node in category `registry_npm`."""

    node_id: str = "registry_npm.semver_guard"
    display_name: str = "SemverGuard"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
