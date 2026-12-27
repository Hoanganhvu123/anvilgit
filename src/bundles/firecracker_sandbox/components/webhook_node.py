"""Workflow trigger node for inbound Firecracker MicroVM webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_firecracker_sandbox_event


class FirecrackerSandboxWebhookNode:
    """Validates and normalizes Firecracker MicroVM webhook deliveries."""

    node_id = "bundle.firecracker_sandbox.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_firecracker_sandbox_event(event_type, payload)
