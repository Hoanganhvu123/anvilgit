"""Workflow trigger node for inbound GPG Sigstore webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_gpg_sigstore_event


class GpgSigstoreWebhookNode:
    """Validates and normalizes GPG Sigstore webhook deliveries."""

    node_id = "bundle.gpg_sigstore.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_gpg_sigstore_event(event_type, payload)
