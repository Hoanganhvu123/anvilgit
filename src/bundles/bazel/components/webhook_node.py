"""Workflow trigger node for inbound Bazel Remote webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_bazel_event


class BazelWebhookNode:
    """Validates and normalizes Bazel Remote webhook deliveries."""

    node_id = "bundle.bazel.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_bazel_event(event_type, payload)
