"""policy.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PolicyPoliciesGuards:
    """Structured guards record for the policy policies subsystem."""

    key: str = "policy.policies.guards"
    layer: str = "security"
    active: bool = True
    tags: tuple[str, ...] = ("max_depth_5", "waiver_ttl", "protected_ref")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_policy_policies_guards(**overrides: object) -> PolicyPoliciesGuards:
    """Build a PolicyPoliciesGuards instance with optional metadata overrides."""
    return PolicyPoliciesGuards(metadata=dict(overrides))
