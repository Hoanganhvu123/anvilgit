"""Workflow trigger node for inbound Modal Runner webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_modal_runner_event


class ModalRunnerWebhookNode:
    """Validates and normalizes Modal Runner webhook deliveries."""

    node_id = "bundle.modal_runner.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_modal_runner_event(event_type, payload)
