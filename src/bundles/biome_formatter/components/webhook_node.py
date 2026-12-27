"""Workflow trigger node for inbound Biome Formatter webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_biome_formatter_event


class BiomeFormatterWebhookNode:
    """Validates and normalizes Biome Formatter webhook deliveries."""

    node_id = "bundle.biome_formatter.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_biome_formatter_event(event_type, payload)
