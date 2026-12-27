"""Workflow action node wrapping `PypiRegistryProvider`."""

from __future__ import annotations

from ..provider import PypiRegistryProvider


class PypiRegistryActionNode:
    """Executes structured actions against PyPI Registry."""

    node_id = "bundle.pypi_registry.action"

    def __init__(self, provider: PypiRegistryProvider | None = None) -> None:
        self.provider = provider or PypiRegistryProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
