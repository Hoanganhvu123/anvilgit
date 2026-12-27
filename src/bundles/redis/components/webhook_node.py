"""Workflow trigger node for inbound Redis webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_redis_event


class RedisWebhookNode:
    """Validates and normalizes Redis webhook deliveries."""

    node_id = "bundle.redis.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_redis_event(event_type, payload)
