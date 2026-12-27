"""Workflow action node wrapping `DatadogProvider`."""

from __future__ import annotations

from ..provider import DatadogProvider


class DatadogActionNode:
    """Executes structured actions against Datadog."""

    node_id = "bundle.datadog.action"

    def __init__(self, provider: DatadogProvider | None = None) -> None:
        self.provider = provider or DatadogProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
