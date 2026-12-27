"""Workflow trigger node for inbound Prometheus webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_prometheus_event


class PrometheusWebhookNode:
    """Validates and normalizes Prometheus webhook deliveries."""

    node_id = "bundle.prometheus.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_prometheus_event(event_type, payload)
