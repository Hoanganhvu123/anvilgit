"""memory_graph.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class MemoryGraphPoliciesGuards:
    """Structured guards record for the memory_graph policies subsystem."""

    key: str = "memory_graph.policies.guards"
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


def build_memory_graph_policies_guards(**overrides: object) -> MemoryGraphPoliciesGuards:
    """Build a MemoryGraphPoliciesGuards instance with optional metadata overrides."""
    return MemoryGraphPoliciesGuards(metadata=dict(overrides))
