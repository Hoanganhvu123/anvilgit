"""AnvilGit component node `registry_npm.dist_tag_set`."""

from __future__ import annotations

from ..base import RegistryNpmComponentBase


class RegistryNpmDistTagSetNode(RegistryNpmComponentBase):
    """Implements the `dist_tag_set` workflow node in category `registry_npm`."""

    node_id: str = "registry_npm.dist_tag_set"
    display_name: str = "DistTagSet"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
