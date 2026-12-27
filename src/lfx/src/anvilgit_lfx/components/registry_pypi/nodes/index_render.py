"""AnvilGit component node `registry_pypi.index_render`."""

from __future__ import annotations

from ..base import RegistryPypiComponentBase


class RegistryPypiIndexRenderNode(RegistryPypiComponentBase):
    """Implements the `index_render` workflow node in category `registry_pypi`."""

    node_id: str = "registry_pypi.index_render"
    display_name: str = "IndexRender"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
