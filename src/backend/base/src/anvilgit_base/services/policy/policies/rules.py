"""policy.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class PolicyPoliciesRules:
    """Structured rules record for the policy policies subsystem."""

    key: str = "policy.policies.rules"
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


def build_policy_policies_rules(**overrides: object) -> PolicyPoliciesRules:
    """Build a PolicyPoliciesRules instance with optional metadata overrides."""
    return PolicyPoliciesRules(metadata=dict(overrides))
