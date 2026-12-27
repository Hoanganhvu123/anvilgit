"""AnvilGit component node `registry_pypi.sha256_check`."""

from __future__ import annotations

from ..base import RegistryPypiComponentBase


class RegistryPypiSha256CheckNode(RegistryPypiComponentBase):
    """Implements the `sha256_check` workflow node in category `registry_pypi`."""

    node_id: str = "registry_pypi.sha256_check"
    display_name: str = "Sha256Check"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
