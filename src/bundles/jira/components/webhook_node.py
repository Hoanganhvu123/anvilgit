"""Workflow trigger node for inbound Jira webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_jira_event


class JiraWebhookNode:
    """Validates and normalizes Jira webhook deliveries."""

    node_id = "bundle.jira.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_jira_event(event_type, payload)
