"""memory_graph.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphBackendsRegistry:
    """Structured registry record for the memory_graph backends subsystem."""

    key: str = "memory_graph.backends.registry"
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


def build_memory_graph_backends_registry(**overrides: object) -> MemoryGraphBackendsRegistry:
    """Build a MemoryGraphBackendsRegistry instance with optional metadata overrides."""
    return MemoryGraphBackendsRegistry(metadata=dict(overrides))
