"""Workflow action node wrapping `CosignProvider`."""

from __future__ import annotations

from ..provider import CosignProvider


class CosignActionNode:
    """Executes structured actions against Cosign."""

    node_id = "bundle.cosign.action"

    def __init__(self, provider: CosignProvider | None = None) -> None:
        self.provider = provider or CosignProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
