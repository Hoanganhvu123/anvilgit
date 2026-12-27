"""Workflow trigger node for inbound Datadog webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_datadog_event


class DatadogWebhookNode:
    """Validates and normalizes Datadog webhook deliveries."""

    node_id = "bundle.datadog.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_datadog_event(event_type, payload)
