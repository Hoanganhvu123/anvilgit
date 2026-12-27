"""Workflow trigger node for inbound Trivy webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_trivy_event


class TrivyWebhookNode:
    """Validates and normalizes Trivy webhook deliveries."""

    node_id = "bundle.trivy.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_trivy_event(event_type, payload)
