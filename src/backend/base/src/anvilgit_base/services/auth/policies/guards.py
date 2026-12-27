"""auth.policies.guards: domain module for AnvilGit."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AuthPoliciesGuards:
    """Structured guards record for the auth policies subsystem."""

    key: str = "auth.policies.guards"
    layer: str = "identity"
    active: bool = True
    tags: tuple[str, ...] = ("jwt_hs256", "api_key_sha256", "jti_blacklist")
    metadata: dict[str, object] = field(default_factory=dict)

    def summarize(self) -> dict[str, object]:
        return {
            "key": self.key,
            "layer": self.layer,
            "active": self.active,
            "tag_count": len(self.tags),
        }


def build_auth_policies_guards(**overrides: object) -> AuthPoliciesGuards:
    """Build a AuthPoliciesGuards instance with optional metadata overrides."""
    return AuthPoliciesGuards(metadata=dict(overrides))
