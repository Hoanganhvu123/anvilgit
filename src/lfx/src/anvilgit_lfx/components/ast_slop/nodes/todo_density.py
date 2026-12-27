"""AnvilGit component node `ast_slop.todo_density`."""

from __future__ import annotations

from ..base import AstSlopComponentBase


class AstSlopTodoDensityNode(AstSlopComponentBase):
    """Implements the `todo_density` workflow node in category `ast_slop`."""

    node_id: str = "ast_slop.todo_density"
    display_name: str = "TodoDensity"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
