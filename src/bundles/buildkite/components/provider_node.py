"""Workflow action node wrapping `BuildkiteProvider`."""

from __future__ import annotations

from ..provider import BuildkiteProvider


class BuildkiteActionNode:
    """Executes structured actions against Buildkite."""

    node_id = "bundle.buildkite.action"

    def __init__(self, provider: BuildkiteProvider | None = None) -> None:
        self.provider = provider or BuildkiteProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
