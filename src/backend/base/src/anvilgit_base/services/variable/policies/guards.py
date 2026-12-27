"""variable.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class VariablePoliciesGuards:
    """Structured guards record for the variable policies subsystem."""

    key: str = "variable.policies.guards"
    layer: str = "infra"
    active: bool = True
    tags: tuple[str, ...] = ("env_merge", "prefix_guard", "freeze_tag")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_variable_policies_guards(**overrides: object) -> VariablePoliciesGuards:
    """Build a VariablePoliciesGuards instance with optional metadata overrides."""
    return VariablePoliciesGuards(metadata=dict(overrides))
