"""memory_graph.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphSchemasModels:
    """Structured models record for the memory_graph schemas subsystem."""

    key: str = "memory_graph.schemas.models"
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


def build_memory_graph_schemas_models(**overrides: object) -> MemoryGraphSchemasModels:
    """Build a MemoryGraphSchemasModels instance with optional metadata overrides."""
    return MemoryGraphSchemasModels(metadata=dict(overrides))
