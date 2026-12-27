"""memory_graph.schemas.inputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphSchemasInputs:
    """Structured inputs record for the memory_graph schemas subsystem."""

    key: str = "memory_graph.schemas.inputs"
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


def build_memory_graph_schemas_inputs(**overrides: object) -> MemoryGraphSchemasInputs:
    """Build a MemoryGraphSchemasInputs instance with optional metadata overrides."""
    return MemoryGraphSchemasInputs(metadata=dict(overrides))
