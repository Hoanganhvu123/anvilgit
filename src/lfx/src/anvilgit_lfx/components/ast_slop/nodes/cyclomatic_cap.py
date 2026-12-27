"""AnvilGit component node `ast_slop.cyclomatic_cap`."""

from __future__ import annotations

from ..base import AstSlopComponentBase


class AstSlopCyclomaticCapNode(AstSlopComponentBase):
    """Implements the `cyclomatic_cap` workflow node in category `ast_slop`."""

    node_id: str = "ast_slop.cyclomatic_cap"
    display_name: str = "CyclomaticCap"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
