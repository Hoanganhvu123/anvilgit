"""Workflow action node wrapping `TailscaleProvider`."""

from __future__ import annotations

from ..provider import TailscaleProvider


class TailscaleActionNode:
    """Executes structured actions against Tailscale."""

    node_id = "bundle.tailscale.action"

    def __init__(self, provider: TailscaleProvider | None = None) -> None:
        self.provider = provider or TailscaleProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
