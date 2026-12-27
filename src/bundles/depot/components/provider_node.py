"""Workflow action node wrapping `DepotProvider`."""

from __future__ import annotations

from ..provider import DepotProvider


class DepotActionNode:
    """Executes structured actions against Depot."""

    node_id = "bundle.depot.action"

    def __init__(self, provider: DepotProvider | None = None) -> None:
        self.provider = provider or DepotProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
