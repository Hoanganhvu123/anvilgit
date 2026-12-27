"""cache.schemas.outputs: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CacheSchemasOutputs:
    """Structured outputs record for the cache schemas subsystem."""

    key: str = "cache.schemas.outputs"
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


def build_cache_schemas_outputs(**overrides: object) -> CacheSchemasOutputs:
    """Build a CacheSchemasOutputs instance with optional metadata overrides."""
    return CacheSchemasOutputs(metadata=dict(overrides))
