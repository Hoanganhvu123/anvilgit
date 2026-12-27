"""AnvilGit component node `ci_dag.artifact_pass`."""

from __future__ import annotations

from ..base import CiDagComponentBase


class CiDagArtifactPassNode(CiDagComponentBase):
    """Implements the `artifact_pass` workflow node in category `ci_dag`."""

    node_id: str = "ci_dag.artifact_pass"
    display_name: str = "ArtifactPass"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
