"""Workflow action node wrapping `SshCaProvider`."""

from __future__ import annotations

from ..provider import SshCaProvider


class SshCaActionNode:
    """Executes structured actions against SSH CA."""

    node_id = "bundle.ssh_ca.action"

    def __init__(self, provider: SshCaProvider | None = None) -> None:
        self.provider = provider or SshCaProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
