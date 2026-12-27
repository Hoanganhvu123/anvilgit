"""Workflow action node wrapping `RustfsProvider`."""

from __future__ import annotations

from ..provider import RustfsProvider


class RustfsActionNode:
    """Executes structured actions against RustFS."""

    node_id = "bundle.rustfs.action"

    def __init__(self, provider: RustfsProvider | None = None) -> None:
        self.provider = provider or RustfsProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
