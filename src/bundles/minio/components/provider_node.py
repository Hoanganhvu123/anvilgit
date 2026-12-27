"""Workflow action node wrapping `MinioProvider`."""

from __future__ import annotations

from ..provider import MinioProvider


class MinioActionNode:
    """Executes structured actions against MinIO."""

    node_id = "bundle.minio.action"

    def __init__(self, provider: MinioProvider | None = None) -> None:
        self.provider = provider or MinioProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
