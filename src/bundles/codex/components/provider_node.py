"""Workflow action node wrapping `CodexProvider`."""

from __future__ import annotations

from ..provider import CodexProvider


class CodexActionNode:
    """Executes structured actions against Codex CLI."""

    node_id = "bundle.codex.action"

    def __init__(self, provider: CodexProvider | None = None) -> None:
        self.provider = provider or CodexProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
