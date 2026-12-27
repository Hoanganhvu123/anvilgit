"""Workflow action node wrapping `BiomeFormatterProvider`."""

from __future__ import annotations

from ..provider import BiomeFormatterProvider


class BiomeFormatterActionNode:
    """Executes structured actions against Biome Formatter."""

    node_id = "bundle.biome_formatter.action"

    def __init__(self, provider: BiomeFormatterProvider | None = None) -> None:
        self.provider = provider or BiomeFormatterProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
