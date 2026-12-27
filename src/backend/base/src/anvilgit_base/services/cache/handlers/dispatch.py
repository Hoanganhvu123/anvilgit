"""cache.handlers.dispatch: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CacheHandlersDispatch:
    """Structured dispatch record for the cache handlers subsystem."""

    key: str = "cache.handlers.dispatch"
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


def build_cache_handlers_dispatch(**overrides: object) -> CacheHandlersDispatch:
    """Build a CacheHandlersDispatch instance with optional metadata overrides."""
    return CacheHandlersDispatch(metadata=dict(overrides))
