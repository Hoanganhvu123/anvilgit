"""Workflow action node wrapping `SqliteProvider`."""

from __future__ import annotations

from ..provider import SqliteProvider


class SqliteActionNode:
    """Executes structured actions against SQLite WAL."""

    node_id = "bundle.sqlite.action"

    def __init__(self, provider: SqliteProvider | None = None) -> None:
        self.provider = provider or SqliteProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
