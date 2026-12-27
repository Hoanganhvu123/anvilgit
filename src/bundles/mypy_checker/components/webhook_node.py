"""Workflow trigger node for inbound mypy Checker webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_mypy_checker_event


class MypyCheckerWebhookNode:
    """Validates and normalizes mypy Checker webhook deliveries."""

    node_id = "bundle.mypy_checker.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_mypy_checker_event(event_type, payload)
