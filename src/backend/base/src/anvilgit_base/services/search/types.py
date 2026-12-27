"""Domain value types for the AnvilGit search service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SearchState(str, Enum):
    """Canonical lifecycle states for search operations."""

    DIRTY = "dirty"
    INDEXING = "indexing"
    READY = "ready"
    COMPACTING = "compacting"


SERVICE_CAPABILITIES: tuple[str, ...] = ("trigram_idx", "symbol_lookup", "change_id_find")
SERVICE_METRICS: tuple[str, ...] = ("index_docs", "query_count", "p95_ms")


@dataclass(slots=True)
class SearchSnapshot:
    """Point-in-time operational snapshot for search."""

    service: str = "search"
    layer: str = "discovery"
    state: SearchState = SearchState.DIRTY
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
