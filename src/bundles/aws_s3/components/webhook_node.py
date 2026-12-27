"""Workflow trigger node for inbound AWS S3 webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_aws_s3_event


class AwsS3WebhookNode:
    """Validates and normalizes AWS S3 webhook deliveries."""

    node_id = "bundle.aws_s3.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_aws_s3_event(event_type, payload)
