"""Workflow action node wrapping `AntigravityProvider`."""

from __future__ import annotations

from ..provider import AntigravityProvider


class AntigravityActionNode:
    """Executes structured actions against Antigravity."""

    node_id = "bundle.antigravity.action"

    def __init__(self, provider: AntigravityProvider | None = None) -> None:
        self.provider = provider or AntigravityProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
