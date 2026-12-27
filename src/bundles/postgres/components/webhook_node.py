"""Workflow trigger node for inbound PostgreSQL webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_postgres_event


class PostgresWebhookNode:
    """Validates and normalizes PostgreSQL webhook deliveries."""

    node_id = "bundle.postgres.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_postgres_event(event_type, payload)
