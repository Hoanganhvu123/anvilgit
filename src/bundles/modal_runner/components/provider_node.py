"""Workflow action node wrapping `ModalRunnerProvider`."""

from __future__ import annotations

from ..provider import ModalRunnerProvider


class ModalRunnerActionNode:
    """Executes structured actions against Modal Runner."""

    node_id = "bundle.modal_runner.action"

    def __init__(self, provider: ModalRunnerProvider | None = None) -> None:
        self.provider = provider or ModalRunnerProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
