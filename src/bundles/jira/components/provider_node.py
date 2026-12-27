"""Workflow action node wrapping `JiraProvider`."""

from __future__ import annotations

from ..provider import JiraProvider


class JiraActionNode:
    """Executes structured actions against Jira."""

    node_id = "bundle.jira.action"

    def __init__(self, provider: JiraProvider | None = None) -> None:
        self.provider = provider or JiraProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
