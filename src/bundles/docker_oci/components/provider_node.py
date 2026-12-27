"""Workflow action node wrapping `DockerOciProvider`."""

from __future__ import annotations

from ..provider import DockerOciProvider


class DockerOciActionNode:
    """Executes structured actions against Docker OCI."""

    node_id = "bundle.docker_oci.action"

    def __init__(self, provider: DockerOciProvider | None = None) -> None:
        self.provider = provider or DockerOciProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
