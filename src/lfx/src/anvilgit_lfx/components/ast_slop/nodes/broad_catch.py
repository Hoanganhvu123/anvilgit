"""AnvilGit component node `ast_slop.broad_catch`."""

from __future__ import annotations

from ..base import AstSlopComponentBase


class AstSlopBroadCatchNode(AstSlopComponentBase):
    """Implements the `broad_catch` workflow node in category `ast_slop`."""

    node_id: str = "ast_slop.broad_catch"
    display_name: str = "BroadCatch"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
