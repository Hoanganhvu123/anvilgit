"""AnvilGit component node `ast_slop.unused_symbol`."""

from __future__ import annotations

from ..base import AstSlopComponentBase


class AstSlopUnusedSymbolNode(AstSlopComponentBase):
    """Implements the `unused_symbol` workflow node in category `ast_slop`."""

    node_id: str = "ast_slop.unused_symbol"
    display_name: str = "UnusedSymbol"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
