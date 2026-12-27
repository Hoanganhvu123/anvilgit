"""Workflow action node wrapping `RuffLinterProvider`."""

from __future__ import annotations

from ..provider import RuffLinterProvider


class RuffLinterActionNode:
    """Executes structured actions against Ruff Linter."""

    node_id = "bundle.ruff_linter.action"

    def __init__(self, provider: RuffLinterProvider | None = None) -> None:
        self.provider = provider or RuffLinterProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
