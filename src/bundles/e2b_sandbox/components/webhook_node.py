"""Workflow trigger node for inbound E2B Sandbox webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_e2b_sandbox_event


class E2bSandboxWebhookNode:
    """Validates and normalizes E2B Sandbox webhook deliveries."""

    node_id = "bundle.e2b_sandbox.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_e2b_sandbox_event(event_type, payload)
