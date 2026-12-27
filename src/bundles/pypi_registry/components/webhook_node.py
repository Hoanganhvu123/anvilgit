"""Workflow trigger node for inbound PyPI Registry webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_pypi_registry_event


class PypiRegistryWebhookNode:
    """Validates and normalizes PyPI Registry webhook deliveries."""

    node_id = "bundle.pypi_registry.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_pypi_registry_event(event_type, payload)
