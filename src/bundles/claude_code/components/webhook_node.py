"""Workflow trigger node for inbound Claude Code webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_claude_code_event


class ClaudeCodeWebhookNode:
    """Validates and normalizes Claude Code webhook deliveries."""

    node_id = "bundle.claude_code.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_claude_code_event(event_type, payload)
