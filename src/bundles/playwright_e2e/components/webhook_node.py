"""Workflow trigger node for inbound Playwright E2E webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_playwright_e2e_event


class PlaywrightE2eWebhookNode:
    """Validates and normalizes Playwright E2E webhook deliveries."""

    node_id = "bundle.playwright_e2e.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_playwright_e2e_event(event_type, payload)
