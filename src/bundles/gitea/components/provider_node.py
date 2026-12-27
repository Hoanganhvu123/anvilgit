"""Workflow action node wrapping `GiteaProvider`."""

from __future__ import annotations

from ..provider import GiteaProvider


class GiteaActionNode:
    """Executes structured actions against Gitea."""

    node_id = "bundle.gitea.action"

    def __init__(self, provider: GiteaProvider | None = None) -> None:
        self.provider = provider or GiteaProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
