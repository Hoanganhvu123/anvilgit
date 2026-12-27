"""AnvilGit component node `registry_cargo.checksum_calc`."""

from __future__ import annotations

from ..base import RegistryCargoComponentBase


class RegistryCargoChecksumCalcNode(RegistryCargoComponentBase):
    """Implements the `checksum_calc` workflow node in category `registry_cargo`."""

    node_id: str = "registry_cargo.checksum_calc"
    display_name: str = "ChecksumCalc"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
