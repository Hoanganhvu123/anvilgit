"""Workflow action node wrapping `GitleaksProvider`."""

from __future__ import annotations

from ..provider import GitleaksProvider


class GitleaksActionNode:
    """Executes structured actions against Gitleaks."""

    node_id = "bundle.gitleaks.action"

    def __init__(self, provider: GitleaksProvider | None = None) -> None:
        self.provider = provider or GitleaksProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
