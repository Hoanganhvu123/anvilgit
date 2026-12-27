"""AnvilGit component node `registry_cargo.sparse_index`."""

from __future__ import annotations

from ..base import RegistryCargoComponentBase


class RegistryCargoSparseIndexNode(RegistryCargoComponentBase):
    """Implements the `sparse_index` workflow node in category `registry_cargo`."""

    node_id: str = "registry_cargo.sparse_index"
    display_name: str = "SparseIndex"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
