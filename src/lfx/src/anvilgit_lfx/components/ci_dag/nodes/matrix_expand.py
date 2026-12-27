"""AnvilGit component node `ci_dag.matrix_expand`."""

from __future__ import annotations

from ..base import CiDagComponentBase


class CiDagMatrixExpandNode(CiDagComponentBase):
    """Implements the `matrix_expand` workflow node in category `ci_dag`."""

    node_id: str = "ci_dag.matrix_expand"
    display_name: str = "MatrixExpand"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
