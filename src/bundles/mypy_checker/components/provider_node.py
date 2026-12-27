"""Workflow action node wrapping `MypyCheckerProvider`."""

from __future__ import annotations

from ..provider import MypyCheckerProvider


class MypyCheckerActionNode:
    """Executes structured actions against mypy Checker."""

    node_id = "bundle.mypy_checker.action"

    def __init__(self, provider: MypyCheckerProvider | None = None) -> None:
        self.provider = provider or MypyCheckerProvider()

    def execute(self, action: str, path: str = "") -> dict[str, object]:
        return {
            "node_id": self.node_id,
            "action": action,
            "target": self.provider.build_url(path),
            "ready": self.provider.probe_ready()["ready"],
        }
