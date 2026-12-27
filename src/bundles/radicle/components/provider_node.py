"""Workflow action node wrapping `RadicleProvider`."""

from __future__ import annotations

from ..provider import RadicleProvider


class RadicleActionNode:
    """Executes structured actions against Radicle."""

    node_id = "bundle.radicle.action"

    def __init__(self, provider: RadicleProvider | None = None) -> None:
        self.provider = provider or RadicleProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
