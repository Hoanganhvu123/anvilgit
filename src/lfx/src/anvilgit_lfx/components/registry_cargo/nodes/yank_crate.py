"""AnvilGit component node `registry_cargo.yank_crate`."""

from __future__ import annotations

from ..base import RegistryCargoComponentBase


class RegistryCargoYankCrateNode(RegistryCargoComponentBase):
    """Implements the `yank_crate` workflow node in category `registry_cargo`."""

    node_id: str = "registry_cargo.yank_crate"
    display_name: str = "YankCrate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
