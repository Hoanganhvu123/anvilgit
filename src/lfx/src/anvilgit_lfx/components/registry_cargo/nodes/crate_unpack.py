"""AnvilGit component node `registry_cargo.crate_unpack`."""

from __future__ import annotations

from ..base import RegistryCargoComponentBase


class RegistryCargoCrateUnpackNode(RegistryCargoComponentBase):
    """Implements the `crate_unpack` workflow node in category `registry_cargo`."""

    node_id: str = "registry_cargo.crate_unpack"
    display_name: str = "CrateUnpack"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
