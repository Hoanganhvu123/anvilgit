"""Workflow trigger node for inbound HashiCorp Vault webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_vault_event


class VaultWebhookNode:
    """Validates and normalizes HashiCorp Vault webhook deliveries."""

    node_id = "bundle.vault.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_vault_event(event_type, payload)
