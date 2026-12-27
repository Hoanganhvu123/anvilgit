"""Workflow trigger node for inbound Ruff Linter webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_ruff_linter_event


class RuffLinterWebhookNode:
    """Validates and normalizes Ruff Linter webhook deliveries."""

    node_id = "bundle.ruff_linter.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_ruff_linter_event(event_type, payload)
