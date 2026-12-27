"""Workflow action node wrapping `GitbutlerProvider`."""

from __future__ import annotations

from ..provider import GitbutlerProvider


class GitbutlerActionNode:
    """Executes structured actions against GitButler."""

    node_id = "bundle.gitbutler.action"

    def __init__(self, provider: GitbutlerProvider | None = None) -> None:
        self.provider = provider or GitbutlerProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
