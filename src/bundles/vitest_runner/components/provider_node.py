"""Workflow action node wrapping `VitestRunnerProvider`."""

from __future__ import annotations

from ..provider import VitestRunnerProvider


class VitestRunnerActionNode:
    """Executes structured actions against Vitest Runner."""

    node_id = "bundle.vitest_runner.action"

    def __init__(self, provider: VitestRunnerProvider | None = None) -> None:
        self.provider = provider or VitestRunnerProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
