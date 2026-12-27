"""AnvilGit component node `registry_pypi.wheel_verify`."""

from __future__ import annotations

from ..base import RegistryPypiComponentBase


class RegistryPypiWheelVerifyNode(RegistryPypiComponentBase):
    """Implements the `wheel_verify` workflow node in category `registry_pypi`."""

    node_id: str = "registry_pypi.wheel_verify"
    display_name: str = "WheelVerify"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
