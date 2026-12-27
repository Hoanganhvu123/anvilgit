"""memory_graph.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphBackendsAdapter:
    """Structured adapter record for the memory_graph backends subsystem."""

    key: str = "memory_graph.backends.adapter"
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


def build_memory_graph_backends_adapter(**overrides: object) -> MemoryGraphBackendsAdapter:
    """Build a MemoryGraphBackendsAdapter instance with optional metadata overrides."""
    return MemoryGraphBackendsAdapter(metadata=dict(overrides))
