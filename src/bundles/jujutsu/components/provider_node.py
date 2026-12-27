"""Workflow action node wrapping `JujutsuProvider`."""

from __future__ import annotations

from ..provider import JujutsuProvider


class JujutsuActionNode:
    """Executes structured actions against Jujutsu (jj)."""

    node_id = "bundle.jujutsu.action"

    def __init__(self, provider: JujutsuProvider | None = None) -> None:
        self.provider = provider or JujutsuProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
