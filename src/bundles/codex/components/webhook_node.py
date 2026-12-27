"""Workflow trigger node for inbound Codex CLI webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_codex_event


class CodexWebhookNode:
    """Validates and normalizes Codex CLI webhook deliveries."""

    node_id = "bundle.codex.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_codex_event(event_type, payload)
