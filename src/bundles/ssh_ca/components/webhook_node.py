"""Workflow trigger node for inbound SSH CA webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_ssh_ca_event


class SshCaWebhookNode:
    """Validates and normalizes SSH CA webhook deliveries."""

    node_id = "bundle.ssh_ca.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_ssh_ca_event(event_type, payload)
