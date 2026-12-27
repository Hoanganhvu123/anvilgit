"""AnvilGit component node `registry_cargo.feature_audit`."""

from __future__ import annotations

from ..base import RegistryCargoComponentBase


class RegistryCargoFeatureAuditNode(RegistryCargoComponentBase):
    """Implements the `feature_audit` workflow node in category `registry_cargo`."""

    node_id: str = "registry_cargo.feature_audit"
    display_name: str = "FeatureAudit"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
