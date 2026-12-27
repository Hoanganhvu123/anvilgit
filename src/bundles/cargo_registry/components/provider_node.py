"""Workflow action node wrapping `CargoRegistryProvider`."""

from __future__ import annotations

from ..provider import CargoRegistryProvider


class CargoRegistryActionNode:
    """Executes structured actions against Cargo Registry."""

    node_id = "bundle.cargo_registry.action"

    def __init__(self, provider: CargoRegistryProvider | None = None) -> None:
        self.provider = provider or CargoRegistryProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
