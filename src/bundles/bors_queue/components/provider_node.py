"""Workflow action node wrapping `BorsQueueProvider`."""

from __future__ import annotations

from ..provider import BorsQueueProvider


class BorsQueueActionNode:
    """Executes structured actions against bors-ng Queue."""

    node_id = "bundle.bors_queue.action"

    def __init__(self, provider: BorsQueueProvider | None = None) -> None:
        self.provider = provider or BorsQueueProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
