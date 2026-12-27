"""memory_graph.handlers.errors: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphHandlersErrors:
    """Structured errors record for the memory_graph handlers subsystem."""

    key: str = "memory_graph.handlers.errors"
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


def build_memory_graph_handlers_errors(**overrides: object) -> MemoryGraphHandlersErrors:
    """Build a MemoryGraphHandlersErrors instance with optional metadata overrides."""
    return MemoryGraphHandlersErrors(metadata=dict(overrides))
