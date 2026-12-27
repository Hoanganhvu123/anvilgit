"""authorization.policies.rules: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthorizationPoliciesRules:
    """Structured rules record for the authorization policies subsystem."""

    key: str = "authorization.policies.rules"
    layer: str = "identity"
    active: bool = True
    tags: tuple[str, ...] = ("org_rbac", "repo_acl", "branch_scope")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_authorization_policies_rules(**overrides: object) -> AuthorizationPoliciesRules:
    """Build a AuthorizationPoliciesRules instance with optional metadata overrides."""
    return AuthorizationPoliciesRules(metadata=dict(overrides))
