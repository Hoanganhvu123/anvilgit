"""Workflow action node wrapping `SlackProvider`."""

from __future__ import annotations

from ..provider import SlackProvider


class SlackActionNode:
    """Executes structured actions against Slack."""

    node_id = "bundle.slack.action"

    def __init__(self, provider: SlackProvider | None = None) -> None:
        self.provider = provider or SlackProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
