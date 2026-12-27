"""Workflow action node wrapping `CursorOriginProvider`."""

from __future__ import annotations

from ..provider import CursorOriginProvider


class CursorOriginActionNode:
    """Executes structured actions against Cursor Origin."""

    node_id = "bundle.cursor_origin.action"

    def __init__(self, provider: CursorOriginProvider | None = None) -> None:
        self.provider = provider or CursorOriginProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
