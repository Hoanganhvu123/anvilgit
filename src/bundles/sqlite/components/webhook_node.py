"""Workflow trigger node for inbound SQLite WAL webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_sqlite_event


class SqliteWebhookNode:
    """Validates and normalizes SQLite WAL webhook deliveries."""

    node_id = "bundle.sqlite.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_sqlite_event(event_type, payload)
