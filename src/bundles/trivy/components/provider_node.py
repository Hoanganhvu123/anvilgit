"""Workflow action node wrapping `TrivyProvider`."""

from __future__ import annotations

from ..provider import TrivyProvider


class TrivyActionNode:
    """Executes structured actions against Trivy."""

    node_id = "bundle.trivy.action"

    def __init__(self, provider: TrivyProvider | None = None) -> None:
        self.provider = provider or TrivyProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
