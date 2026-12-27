"""cache.backends.health: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CacheBackendsHealth:
    """Structured health record for the cache backends subsystem."""

    key: str = "cache.backends.health"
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


def build_cache_backends_health(**overrides: object) -> CacheBackendsHealth:
    """Build a CacheBackendsHealth instance with optional metadata overrides."""
    return CacheBackendsHealth(metadata=dict(overrides))
