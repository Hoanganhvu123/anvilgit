"""Workflow trigger node for inbound Jujutsu (jj) webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_jujutsu_event


class JujutsuWebhookNode:
    """Validates and normalizes Jujutsu (jj) webhook deliveries."""

    node_id = "bundle.jujutsu.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_jujutsu_event(event_type, payload)
