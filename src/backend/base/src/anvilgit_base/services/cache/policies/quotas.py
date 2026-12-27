"""cache.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class CachePoliciesQuotas:
    """Structured quotas record for the cache policies subsystem."""

    key: str = "cache.policies.quotas"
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


def build_cache_policies_quotas(**overrides: object) -> CachePoliciesQuotas:
    """Build a CachePoliciesQuotas instance with optional metadata overrides."""
    return CachePoliciesQuotas(metadata=dict(overrides))
