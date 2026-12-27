"""Workflow action node wrapping `AwsS3Provider`."""

from __future__ import annotations

from ..provider import AwsS3Provider


class AwsS3ActionNode:
    """Executes structured actions against AWS S3."""

    node_id = "bundle.aws_s3.action"

    def __init__(self, provider: AwsS3Provider | None = None) -> None:
        self.provider = provider or AwsS3Provider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
