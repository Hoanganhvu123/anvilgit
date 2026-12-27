"""Workflow action node wrapping `ForgejoProvider`."""

from __future__ import annotations

from ..provider import ForgejoProvider


class ForgejoActionNode:
    """Executes structured actions against Forgejo."""

    node_id = "bundle.forgejo.action"

    def __init__(self, provider: ForgejoProvider | None = None) -> None:
        self.provider = provider or ForgejoProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
