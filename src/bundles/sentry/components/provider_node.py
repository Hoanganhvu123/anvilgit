"""Workflow action node wrapping `SentryProvider`."""

from __future__ import annotations

from ..provider import SentryProvider


class SentryActionNode:
    """Executes structured actions against Sentry."""

    node_id = "bundle.sentry.action"

    def __init__(self, provider: SentryProvider | None = None) -> None:
        self.provider = provider or SentryProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
