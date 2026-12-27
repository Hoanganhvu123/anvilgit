"""Workflow trigger node for inbound PagerDuty webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_pagerduty_event


class PagerdutyWebhookNode:
    """Validates and normalizes PagerDuty webhook deliveries."""

    node_id = "bundle.pagerduty.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_pagerduty_event(event_type, payload)
