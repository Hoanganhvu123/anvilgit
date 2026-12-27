"""Workflow action node wrapping `NpmRegistryProvider`."""

from __future__ import annotations

from ..provider import NpmRegistryProvider


class NpmRegistryActionNode:
    """Executes structured actions against npm Registry."""

    node_id = "bundle.npm_registry.action"

    def __init__(self, provider: NpmRegistryProvider | None = None) -> None:
        self.provider = provider or NpmRegistryProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
