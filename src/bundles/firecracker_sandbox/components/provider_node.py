"""Workflow action node wrapping `FirecrackerSandboxProvider`."""

from __future__ import annotations

from ..provider import FirecrackerSandboxProvider


class FirecrackerSandboxActionNode:
    """Executes structured actions against Firecracker MicroVM."""

    node_id = "bundle.firecracker_sandbox.action"

    def __init__(self, provider: FirecrackerSandboxProvider | None = None) -> None:
        self.provider = provider or FirecrackerSandboxProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
