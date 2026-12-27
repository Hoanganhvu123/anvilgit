"""Workflow trigger node for inbound Gitleaks webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_gitleaks_event


class GitleaksWebhookNode:
    """Validates and normalizes Gitleaks webhook deliveries."""

    node_id = "bundle.gitleaks.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_gitleaks_event(event_type, payload)
