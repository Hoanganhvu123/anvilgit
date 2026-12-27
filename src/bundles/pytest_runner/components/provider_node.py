"""Workflow action node wrapping `PytestRunnerProvider`."""

from __future__ import annotations

from ..provider import PytestRunnerProvider


class PytestRunnerActionNode:
    """Executes structured actions against Pytest Runner."""

    node_id = "bundle.pytest_runner.action"

    def __init__(self, provider: PytestRunnerProvider | None = None) -> None:
        self.provider = provider or PytestRunnerProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
