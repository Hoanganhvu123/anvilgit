"""Domain value types for the AnvilGit cache service."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class CacheState(str, Enum):
    """Canonical lifecycle states for cache operations."""

    COLD = "cold"
    WARM = "warm"
    STALE = "stale"
    EVICTED = "evicted"


SERVICE_CAPABILITIES: tuple[str, ...] = ("lru_memory", "redis_adapter", "ttl_jitter")
SERVICE_METRICS: tuple[str, ...] = ("cache_hit", "cache_miss", "evictions")


@dataclass(slots=True)
class CacheSnapshot:
    """Point-in-time operational snapshot for cache."""

    service: str = "cache"
    layer: str = "infra"
    state: CacheState = CacheState.COLD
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
