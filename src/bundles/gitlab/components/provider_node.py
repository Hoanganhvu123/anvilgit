"""Workflow action node wrapping `GitlabProvider`."""

from __future__ import annotations

from ..provider import GitlabProvider


class GitlabActionNode:
    """Executes structured actions against GitLab."""

    node_id = "bundle.gitlab.action"

    def __init__(self, provider: GitlabProvider | None = None) -> None:
        self.provider = provider or GitlabProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
