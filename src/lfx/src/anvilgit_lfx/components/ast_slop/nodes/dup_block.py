"""AnvilGit component node `ast_slop.dup_block`."""

from __future__ import annotations

from ..base import AstSlopComponentBase


class AstSlopDupBlockNode(AstSlopComponentBase):
    """Implements the `dup_block` workflow node in category `ast_slop`."""

    node_id: str = "ast_slop.dup_block"
    display_name: str = "DupBlock"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
