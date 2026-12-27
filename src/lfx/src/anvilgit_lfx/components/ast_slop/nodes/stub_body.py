"""AnvilGit component node `ast_slop.stub_body`."""

from __future__ import annotations

from ..base import AstSlopComponentBase


class AstSlopStubBodyNode(AstSlopComponentBase):
    """Implements the `stub_body` workflow node in category `ast_slop`."""

    node_id: str = "ast_slop.stub_body"
    display_name: str = "StubBody"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
