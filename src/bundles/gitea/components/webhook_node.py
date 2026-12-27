"""Workflow trigger node for inbound Gitea webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_gitea_event


class GiteaWebhookNode:
    """Validates and normalizes Gitea webhook deliveries."""

    node_id = "bundle.gitea.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_gitea_event(event_type, payload)
