"""Workflow trigger node for inbound OpenTelemetry webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_opentelemetry_event


class OpentelemetryWebhookNode:
    """Validates and normalizes OpenTelemetry webhook deliveries."""

    node_id = "bundle.opentelemetry.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_opentelemetry_event(event_type, payload)
