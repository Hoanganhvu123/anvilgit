"""Workflow action node wrapping `OpenhandsProvider`."""

from __future__ import annotations

from ..provider import OpenhandsProvider


class OpenhandsActionNode:
    """Executes structured actions against OpenHands."""

    node_id = "bundle.openhands.action"

    def __init__(self, provider: OpenhandsProvider | None = None) -> None:
        self.provider = provider or OpenhandsProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
