"""Workflow action node wrapping `PrometheusProvider`."""

from __future__ import annotations

from ..provider import PrometheusProvider


class PrometheusActionNode:
    """Executes structured actions against Prometheus."""

    node_id = "bundle.prometheus.action"

    def __init__(self, provider: PrometheusProvider | None = None) -> None:
        self.provider = provider or PrometheusProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
