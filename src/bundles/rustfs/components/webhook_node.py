"""Workflow trigger node for inbound RustFS webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_rustfs_event


class RustfsWebhookNode:
    """Validates and normalizes RustFS webhook deliveries."""

    node_id = "bundle.rustfs.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_rustfs_event(event_type, payload)
