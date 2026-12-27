"""AnvilGit component node `registry_npm.audit_deps`."""

from __future__ import annotations

from ..base import RegistryNpmComponentBase


class RegistryNpmAuditDepsNode(RegistryNpmComponentBase):
    """Implements the `audit_deps` workflow node in category `registry_npm`."""

    node_id: str = "registry_npm.audit_deps"
    display_name: str = "AuditDeps"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
