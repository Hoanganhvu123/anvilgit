"""Workflow action node wrapping `FlyMachinesProvider`."""

from __future__ import annotations

from ..provider import FlyMachinesProvider


class FlyMachinesActionNode:
    """Executes structured actions against Fly Machines."""

    node_id = "bundle.fly_machines.action"

    def __init__(self, provider: FlyMachinesProvider | None = None) -> None:
        self.provider = provider or FlyMachinesProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
