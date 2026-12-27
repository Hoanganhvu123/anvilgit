"""Workflow trigger node for inbound Bitbucket webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_bitbucket_event


class BitbucketWebhookNode:
    """Validates and normalizes Bitbucket webhook deliveries."""

    node_id = "bundle.bitbucket.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_bitbucket_event(event_type, payload)
