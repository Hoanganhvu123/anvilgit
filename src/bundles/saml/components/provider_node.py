"""Workflow action node wrapping `SamlProvider`."""

from __future__ import annotations

from ..provider import SamlProvider


class SamlActionNode:
    """Executes structured actions against SAML 2.0."""

    node_id = "bundle.saml.action"

    def __init__(self, provider: SamlProvider | None = None) -> None:
        self.provider = provider or SamlProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
