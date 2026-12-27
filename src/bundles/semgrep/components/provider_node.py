"""Workflow action node wrapping `SemgrepProvider`."""

from __future__ import annotations

from ..provider import SemgrepProvider


class SemgrepActionNode:
    """Executes structured actions against Semgrep."""

    node_id = "bundle.semgrep.action"

    def __init__(self, provider: SemgrepProvider | None = None) -> None:
        self.provider = provider or SemgrepProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
