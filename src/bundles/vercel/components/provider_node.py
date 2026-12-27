"""Workflow action node wrapping `VercelProvider`."""

from __future__ import annotations

from ..provider import VercelProvider


class VercelActionNode:
    """Executes structured actions against Vercel."""

    node_id = "bundle.vercel.action"

    def __init__(self, provider: VercelProvider | None = None) -> None:
        self.provider = provider or VercelProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
