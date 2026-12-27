"""AnvilGit component node `registry_oci.digest_verify`."""

from __future__ import annotations

from ..base import RegistryOciComponentBase


class RegistryOciDigestVerifyNode(RegistryOciComponentBase):
    """Implements the `digest_verify` workflow node in category `registry_oci`."""

    node_id: str = "registry_oci.digest_verify"
    display_name: str = "DigestVerify"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
