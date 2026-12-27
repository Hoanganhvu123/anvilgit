"""AnvilGit component node `memory_graph.prompt_digest`."""

from __future__ import annotations

from ..base import MemoryGraphComponentBase


class MemoryGraphPromptDigestNode(MemoryGraphComponentBase):
    """Implements the `prompt_digest` workflow node in category `memory_graph`."""

    node_id: str = "memory_graph.prompt_digest"
    display_name: str = "PromptDigest"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
