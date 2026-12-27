"""Workflow trigger node for inbound GitLab webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_gitlab_event


class GitlabWebhookNode:
    """Validates and normalizes GitLab webhook deliveries."""

    node_id = "bundle.gitlab.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_gitlab_event(event_type, payload)
