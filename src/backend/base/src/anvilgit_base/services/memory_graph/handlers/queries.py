"""memory_graph.handlers.queries: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphHandlersQueries:
    """Structured queries record for the memory_graph handlers subsystem."""

    key: str = "memory_graph.handlers.queries"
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


def build_memory_graph_handlers_queries(**overrides: object) -> MemoryGraphHandlersQueries:
    """Build a MemoryGraphHandlersQueries instance with optional metadata overrides."""
    return MemoryGraphHandlersQueries(metadata=dict(overrides))
