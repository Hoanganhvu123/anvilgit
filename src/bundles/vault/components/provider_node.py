"""Workflow action node wrapping `VaultProvider`."""

from __future__ import annotations

from ..provider import VaultProvider


class VaultActionNode:
    """Executes structured actions against HashiCorp Vault."""

    node_id = "bundle.vault.action"

    def __init__(self, provider: VaultProvider | None = None) -> None:
        self.provider = provider or VaultProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
