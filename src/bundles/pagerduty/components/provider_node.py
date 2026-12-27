"""Workflow action node wrapping `PagerdutyProvider`."""

from __future__ import annotations

from ..provider import PagerdutyProvider


class PagerdutyActionNode:
    """Executes structured actions against PagerDuty."""

    node_id = "bundle.pagerduty.action"

    def __init__(self, provider: PagerdutyProvider | None = None) -> None:
        self.provider = provider or PagerdutyProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
