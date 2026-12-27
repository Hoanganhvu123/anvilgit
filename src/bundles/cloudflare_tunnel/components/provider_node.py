"""Workflow action node wrapping `CloudflareTunnelProvider`."""

from __future__ import annotations

from ..provider import CloudflareTunnelProvider


class CloudflareTunnelActionNode:
    """Executes structured actions against Cloudflare Tunnel."""

    node_id = "bundle.cloudflare_tunnel.action"

    def __init__(self, provider: CloudflareTunnelProvider | None = None) -> None:
        self.provider = provider or CloudflareTunnelProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
