"""Workflow trigger node for inbound Semgrep webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_semgrep_event


class SemgrepWebhookNode:
    """Validates and normalizes Semgrep webhook deliveries."""

    node_id = "bundle.semgrep.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_semgrep_event(event_type, payload)
