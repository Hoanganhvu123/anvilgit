"""Workflow action node wrapping `TurborepoProvider`."""

from __future__ import annotations

from ..provider import TurborepoProvider


class TurborepoActionNode:
    """Executes structured actions against Turborepo."""

    node_id = "bundle.turborepo.action"

    def __init__(self, provider: TurborepoProvider | None = None) -> None:
        self.provider = provider or TurborepoProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
