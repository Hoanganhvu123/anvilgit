"""Workflow action node wrapping `K8sRunnerProvider`."""

from __future__ import annotations

from ..provider import K8sRunnerProvider


class K8sRunnerActionNode:
    """Executes structured actions against Kubernetes Runner."""

    node_id = "bundle.k8s_runner.action"

    def __init__(self, provider: K8sRunnerProvider | None = None) -> None:
        self.provider = provider or K8sRunnerProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
