"""Workflow trigger node for inbound Slack webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_slack_event


class SlackWebhookNode:
    """Validates and normalizes Slack webhook deliveries."""

    node_id = "bundle.slack.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_slack_event(event_type, payload)
