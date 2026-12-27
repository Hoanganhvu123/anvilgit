"""Workflow action node wrapping `OidcProvider`."""

from __future__ import annotations

from ..provider import OidcProvider


class OidcActionNode:
    """Executes structured actions against OIDC Provider."""

    node_id = "bundle.oidc.action"

    def __init__(self, provider: OidcProvider | None = None) -> None:
        self.provider = provider or OidcProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
