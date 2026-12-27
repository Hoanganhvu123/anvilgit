"""Workflow action node wrapping `GrafanaProvider`."""

from __future__ import annotations

from ..provider import GrafanaProvider


class GrafanaActionNode:
    """Executes structured actions against Grafana."""

    node_id = "bundle.grafana.action"

    def __init__(self, provider: GrafanaProvider | None = None) -> None:
        self.provider = provider or GrafanaProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
