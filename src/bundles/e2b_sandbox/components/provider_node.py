"""Workflow action node wrapping `E2bSandboxProvider`."""

from __future__ import annotations

from ..provider import E2bSandboxProvider


class E2bSandboxActionNode:
    """Executes structured actions against E2B Sandbox."""

    node_id = "bundle.e2b_sandbox.action"

    def __init__(self, provider: E2bSandboxProvider | None = None) -> None:
        self.provider = provider or E2bSandboxProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
