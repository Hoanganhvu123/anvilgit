"""Workflow action node wrapping `NixProvider`."""

from __future__ import annotations

from ..provider import NixProvider


class NixActionNode:
    """Executes structured actions against Nix Flakes."""

    node_id = "bundle.nix.action"

    def __init__(self, provider: NixProvider | None = None) -> None:
        self.provider = provider or NixProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
