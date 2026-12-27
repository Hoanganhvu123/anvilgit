"""Workflow trigger node for inbound Pytest Runner webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_pytest_runner_event


class PytestRunnerWebhookNode:
    """Validates and normalizes Pytest Runner webhook deliveries."""

    node_id = "bundle.pytest_runner.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_pytest_runner_event(event_type, payload)
