"""cache.backends.adapter: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CacheBackendsAdapter:
    """Structured adapter record for the cache backends subsystem."""

    key: str = "cache.backends.adapter"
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


def build_cache_backends_adapter(**overrides: object) -> CacheBackendsAdapter:
    """Build a CacheBackendsAdapter instance with optional metadata overrides."""
    return CacheBackendsAdapter(metadata=dict(overrides))
