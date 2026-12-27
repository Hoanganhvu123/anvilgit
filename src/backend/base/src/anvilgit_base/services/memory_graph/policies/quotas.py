"""memory_graph.policies.quotas: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphPoliciesQuotas:
    """Structured quotas record for the memory_graph policies subsystem."""

    key: str = "memory_graph.policies.quotas"
    layer: str = "agent"
    active: bool = True
    tags: tuple[str, ...] = ("sha_binding", "prompt_hash", "rebase_carry")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_memory_graph_policies_quotas(**overrides: object) -> MemoryGraphPoliciesQuotas:
    """Build a MemoryGraphPoliciesQuotas instance with optional metadata overrides."""
    return MemoryGraphPoliciesQuotas(metadata=dict(overrides))
