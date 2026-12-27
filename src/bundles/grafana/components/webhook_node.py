"""Workflow trigger node for inbound Grafana webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_grafana_event


class GrafanaWebhookNode:
    """Validates and normalizes Grafana webhook deliveries."""

    node_id = "bundle.grafana.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_grafana_event(event_type, payload)
