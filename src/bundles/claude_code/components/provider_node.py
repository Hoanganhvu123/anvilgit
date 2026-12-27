"""Workflow action node wrapping `ClaudeCodeProvider`."""

from __future__ import annotations

from ..provider import ClaudeCodeProvider


class ClaudeCodeActionNode:
    """Executes structured actions against Claude Code."""

    node_id = "bundle.claude_code.action"

    def __init__(self, provider: ClaudeCodeProvider | None = None) -> None:
        self.provider = provider or ClaudeCodeProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
