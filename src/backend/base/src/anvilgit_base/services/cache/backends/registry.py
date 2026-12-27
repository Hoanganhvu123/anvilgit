"""cache.backends.registry: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CacheBackendsRegistry:
    """Structured registry record for the cache backends subsystem."""

    key: str = "cache.backends.registry"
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


def build_cache_backends_registry(**overrides: object) -> CacheBackendsRegistry:
    """Build a CacheBackendsRegistry instance with optional metadata overrides."""
    return CacheBackendsRegistry(metadata=dict(overrides))
