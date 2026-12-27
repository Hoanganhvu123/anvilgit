"""AnvilGit component node `ci_dag.build_edges`."""

from __future__ import annotations

from ..base import CiDagComponentBase


class CiDagBuildEdgesNode(CiDagComponentBase):
    """Implements the `build_edges` workflow node in category `ci_dag`."""

    node_id: str = "ci_dag.build_edges"
    display_name: str = "BuildEdges"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
