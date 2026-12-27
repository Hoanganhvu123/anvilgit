"""memory_graph.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphSchemasOutputs:
    """Structured outputs record for the memory_graph schemas subsystem."""

    key: str = "memory_graph.schemas.outputs"
    layer: str = "agent"
    active: bool = True
    tags: tuple[str, ...] = ("sha_binding", "prompt_hash", "rebase_carry")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_memory_graph_schemas_outputs(**overrides: object) -> MemoryGraphSchemasOutputs:
    """Build a MemoryGraphSchemasOutputs instance with optional metadata overrides."""
    return MemoryGraphSchemasOutputs(metadata=dict(overrides))
