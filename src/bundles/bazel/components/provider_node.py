"""Workflow action node wrapping `BazelProvider`."""

from __future__ import annotations

from ..provider import BazelProvider


class BazelActionNode:
    """Executes structured actions against Bazel Remote."""

    node_id = "bundle.bazel.action"

    def __init__(self, provider: BazelProvider | None = None) -> None:
        self.provider = provider or BazelProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
