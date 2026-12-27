"""Workflow action node wrapping `PostgresProvider`."""

from __future__ import annotations

from ..provider import PostgresProvider


class PostgresActionNode:
    """Executes structured actions against PostgreSQL."""

    node_id = "bundle.postgres.action"

    def __init__(self, provider: PostgresProvider | None = None) -> None:
        self.provider = provider or PostgresProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
