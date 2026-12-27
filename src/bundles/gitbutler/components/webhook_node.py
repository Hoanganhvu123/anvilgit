"""Workflow trigger node for inbound GitButler webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_gitbutler_event


class GitbutlerWebhookNode:
    """Validates and normalizes GitButler webhook deliveries."""

    node_id = "bundle.gitbutler.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_gitbutler_event(event_type, payload)
