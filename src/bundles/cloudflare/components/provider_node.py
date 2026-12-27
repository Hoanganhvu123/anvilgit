"""Workflow action node wrapping `CloudflareProvider`."""

from __future__ import annotations

from ..provider import CloudflareProvider


class CloudflareActionNode:
    """Executes structured actions against Cloudflare."""

    node_id = "bundle.cloudflare.action"

    def __init__(self, provider: CloudflareProvider | None = None) -> None:
        self.provider = provider or CloudflareProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
