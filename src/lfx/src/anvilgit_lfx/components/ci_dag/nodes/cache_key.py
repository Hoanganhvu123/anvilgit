"""AnvilGit component node `ci_dag.cache_key`."""

from __future__ import annotations

from ..base import CiDagComponentBase


class CiDagCacheKeyNode(CiDagComponentBase):
    """Implements the `cache_key` workflow node in category `ci_dag`."""

    node_id: str = "ci_dag.cache_key"
    display_name: str = "CacheKey"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
