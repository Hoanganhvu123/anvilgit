"""cache.handlers.events: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CacheHandlersEvents:
    """Structured events record for the cache handlers subsystem."""

    key: str = "cache.handlers.events"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("lru_memory", "redis_adapter", "ttl_jitter")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_cache_handlers_events(**overrides: object) -> CacheHandlersEvents:
    """Build a CacheHandlersEvents instance with optional metadata overrides."""
    return CacheHandlersEvents(metadata=dict(overrides))
