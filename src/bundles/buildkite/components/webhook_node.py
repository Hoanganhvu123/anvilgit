"""Workflow trigger node for inbound Buildkite webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_buildkite_event


class BuildkiteWebhookNode:
    """Validates and normalizes Buildkite webhook deliveries."""

    node_id = "bundle.buildkite.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_buildkite_event(event_type, payload)
