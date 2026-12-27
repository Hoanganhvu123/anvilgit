"""Workflow trigger node for inbound GitHub webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_github_event


class GithubWebhookNode:
    """Validates and normalizes GitHub webhook deliveries."""

    node_id = "bundle.github.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_github_event(event_type, payload)
