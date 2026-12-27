"""AnvilGit component node `ci_dag.parse_spec`."""

from __future__ import annotations

from ..base import CiDagComponentBase


class CiDagParseSpecNode(CiDagComponentBase):
    """Implements the `parse_spec` workflow node in category `ci_dag`."""

    node_id: str = "ci_dag.parse_spec"
    display_name: str = "ParseSpec"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
