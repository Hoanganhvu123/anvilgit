"""AnvilGit component node `registry_pypi.yank_release`."""

from __future__ import annotations

from ..base import RegistryPypiComponentBase


class RegistryPypiYankReleaseNode(RegistryPypiComponentBase):
    """Implements the `yank_release` workflow node in category `registry_pypi`."""

    node_id: str = "registry_pypi.yank_release"
    display_name: str = "YankRelease"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
