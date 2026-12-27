"""AnvilGit component node `registry_pypi.version_pin`."""

from __future__ import annotations

from ..base import RegistryPypiComponentBase


class RegistryPypiVersionPinNode(RegistryPypiComponentBase):
    """Implements the `version_pin` workflow node in category `registry_pypi`."""

    node_id: str = "registry_pypi.version_pin"
    display_name: str = "VersionPin"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
