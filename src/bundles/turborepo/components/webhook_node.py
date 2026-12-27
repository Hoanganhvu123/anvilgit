"""Workflow trigger node for inbound Turborepo webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_turborepo_event


class TurborepoWebhookNode:
    """Validates and normalizes Turborepo webhook deliveries."""

    node_id = "bundle.turborepo.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_turborepo_event(event_type, payload)
