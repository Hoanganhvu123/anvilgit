"""Workflow trigger node for inbound Nix Flakes webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_nix_event


class NixWebhookNode:
    """Validates and normalizes Nix Flakes webhook deliveries."""

    node_id = "bundle.nix.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_nix_event(event_type, payload)
