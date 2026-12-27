"""AnvilGit component node `ast_slop.slop_score`."""

from __future__ import annotations

from ..base import AstSlopComponentBase


class AstSlopSlopScoreNode(AstSlopComponentBase):
    """Implements the `slop_score` workflow node in category `ast_slop`."""

    node_id: str = "ast_slop.slop_score"
    display_name: str = "SlopScore"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
