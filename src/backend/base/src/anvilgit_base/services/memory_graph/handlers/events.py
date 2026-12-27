"""memory_graph.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphHandlersEvents:
    """Structured events record for the memory_graph handlers subsystem."""

    key: str = "memory_graph.handlers.events"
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


def build_memory_graph_handlers_events(**overrides: object) -> MemoryGraphHandlersEvents:
    """Build a MemoryGraphHandlersEvents instance with optional metadata overrides."""
    return MemoryGraphHandlersEvents(metadata=dict(overrides))
