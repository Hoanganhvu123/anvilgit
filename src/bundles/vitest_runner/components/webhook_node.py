"""Workflow trigger node for inbound Vitest Runner webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_vitest_runner_event


class VitestRunnerWebhookNode:
    """Validates and normalizes Vitest Runner webhook deliveries."""

    node_id = "bundle.vitest_runner.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_vitest_runner_event(event_type, payload)
