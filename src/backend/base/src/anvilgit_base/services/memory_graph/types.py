"""Domain value types for the AnvilGit memory_graph service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class MemoryGraphState(str, Enum):
    """Canonical lifecycle states for memory_graph operations."""

    UNLINKED = "unlinked"
    INDEXED = "indexed"
    VERIFIED = "verified"
    ARCHIVED = "archived"


SERVICE_CAPABILITIES: tuple[str, ...] = ("sha_binding", "prompt_hash", "rebase_carry")
SERVICE_METRICS: tuple[str, ...] = ("nodes_total", "edges_total", "lineage_hops")


@dataclass(slots=True)
class MemoryGraphSnapshot:
    """Point-in-time operational snapshot for memory_graph."""

    service: str = "memory_graph"
    layer: str = "agent"
    state: MemoryGraphState = MemoryGraphState.UNLINKED
    active_items: int = 0
    counters: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "service": self.service,
            "layer": self.layer,
            "state": self.state.value,
            "active_items": self.active_items,
            "counters": dict(self.counters),
        }
