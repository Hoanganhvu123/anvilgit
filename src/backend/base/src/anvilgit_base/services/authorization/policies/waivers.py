"""authorization.policies.waivers: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthorizationPoliciesWaivers:
    """Structured waivers record for the authorization policies subsystem."""

    key: str = "authorization.policies.waivers"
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


def build_authorization_policies_waivers(**overrides: object) -> AuthorizationPoliciesWaivers:
    """Build a AuthorizationPoliciesWaivers instance with optional metadata overrides."""
    return AuthorizationPoliciesWaivers(metadata=dict(overrides))
