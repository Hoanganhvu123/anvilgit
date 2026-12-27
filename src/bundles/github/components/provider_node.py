"""Workflow action node wrapping `GithubProvider`."""

from __future__ import annotations

from ..provider import GithubProvider


class GithubActionNode:
    """Executes structured actions against GitHub."""

    node_id = "bundle.github.action"

    def __init__(self, provider: GithubProvider | None = None) -> None:
        self.provider = provider or GithubProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
