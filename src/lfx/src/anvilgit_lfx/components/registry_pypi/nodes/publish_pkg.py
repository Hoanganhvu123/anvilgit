"""AnvilGit component node `registry_pypi.publish_pkg`."""

from __future__ import annotations

from ..base import RegistryPypiComponentBase


class RegistryPypiPublishPkgNode(RegistryPypiComponentBase):
    """Implements the `publish_pkg` workflow node in category `registry_pypi`."""

    node_id: str = "registry_pypi.publish_pkg"
    display_name: str = "PublishPkg"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
