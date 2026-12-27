"""Workflow trigger node for inbound Cursor Origin webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_cursor_origin_event


class CursorOriginWebhookNode:
    """Validates and normalizes Cursor Origin webhook deliveries."""

    node_id = "bundle.cursor_origin.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_cursor_origin_event(event_type, payload)
