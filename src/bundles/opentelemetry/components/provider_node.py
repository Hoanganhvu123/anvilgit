"""Workflow action node wrapping `OpentelemetryProvider`."""

from __future__ import annotations

from ..provider import OpentelemetryProvider


class OpentelemetryActionNode:
    """Executes structured actions against OpenTelemetry."""

    node_id = "bundle.opentelemetry.action"

    def __init__(self, provider: OpentelemetryProvider | None = None) -> None:
        self.provider = provider or OpentelemetryProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
