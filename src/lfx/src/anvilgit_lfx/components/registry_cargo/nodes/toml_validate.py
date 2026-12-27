"""AnvilGit component node `registry_cargo.toml_validate`."""

from __future__ import annotations

from ..base import RegistryCargoComponentBase


class RegistryCargoTomlValidateNode(RegistryCargoComponentBase):
    """Implements the `toml_validate` workflow node in category `registry_cargo`."""

    node_id: str = "registry_cargo.toml_validate"
    display_name: str = "TomlValidate"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
