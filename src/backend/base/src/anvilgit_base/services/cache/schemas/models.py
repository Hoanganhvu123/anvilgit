"""cache.schemas.models: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CacheSchemasModels:
    """Structured models record for the cache schemas subsystem."""

    key: str = "cache.schemas.models"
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


def build_cache_schemas_models(**overrides: object) -> CacheSchemasModels:
    """Build a CacheSchemasModels instance with optional metadata overrides."""
    return CacheSchemasModels(metadata=dict(overrides))
