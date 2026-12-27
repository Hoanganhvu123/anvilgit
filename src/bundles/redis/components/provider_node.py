"""Workflow action node wrapping `RedisProvider`."""

from __future__ import annotations

from ..provider import RedisProvider


class RedisActionNode:
    """Executes structured actions against Redis."""

    node_id = "bundle.redis.action"

    def __init__(self, provider: RedisProvider | None = None) -> None:
        self.provider = provider or RedisProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
