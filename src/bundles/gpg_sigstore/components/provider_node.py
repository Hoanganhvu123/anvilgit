"""Workflow action node wrapping `GpgSigstoreProvider`."""

from __future__ import annotations

from ..provider import GpgSigstoreProvider


class GpgSigstoreActionNode:
    """Executes structured actions against GPG Sigstore."""

    node_id = "bundle.gpg_sigstore.action"

    def __init__(self, provider: GpgSigstoreProvider | None = None) -> None:
        self.provider = provider or GpgSigstoreProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
