"""Workflow trigger node for inbound MinIO webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_minio_event


class MinioWebhookNode:
    """Validates and normalizes MinIO webhook deliveries."""

    node_id = "bundle.minio.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_minio_event(event_type, payload)
