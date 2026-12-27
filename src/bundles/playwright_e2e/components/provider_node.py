"""Workflow action node wrapping `PlaywrightE2eProvider`."""

from __future__ import annotations

from ..provider import PlaywrightE2eProvider


class PlaywrightE2eActionNode:
    """Executes structured actions against Playwright E2E."""

    node_id = "bundle.playwright_e2e.action"

    def __init__(self, provider: PlaywrightE2eProvider | None = None) -> None:
        self.provider = provider or PlaywrightE2eProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
