"""Workflow action node wrapping `WoodpeckerProvider`."""

from __future__ import annotations

from ..provider import WoodpeckerProvider


class WoodpeckerActionNode:
    """Executes structured actions against Woodpecker CI."""

    node_id = "bundle.woodpecker.action"

    def __init__(self, provider: WoodpeckerProvider | None = None) -> None:
        self.provider = provider or WoodpeckerProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
