"""AnvilGit component node `ast_slop.empty_except`."""

from __future__ import annotations

from ..base import AstSlopComponentBase


class AstSlopEmptyExceptNode(AstSlopComponentBase):
    """Implements the `empty_except` workflow node in category `ast_slop`."""

    node_id: str = "ast_slop.empty_except"
    display_name: str = "EmptyExcept"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
