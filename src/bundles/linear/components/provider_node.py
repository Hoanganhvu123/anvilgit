"""Workflow action node wrapping `LinearProvider`."""

from __future__ import annotations

from ..provider import LinearProvider


class LinearActionNode:
    """Executes structured actions against Linear."""

    node_id = "bundle.linear.action"

    def __init__(self, provider: LinearProvider | None = None) -> None:
        self.provider = provider or LinearProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
